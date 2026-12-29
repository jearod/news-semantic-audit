import argparse
from collections import Counter
from datetime import timedelta
from difflib import SequenceMatcher
from itertools import combinations
import json
import logging
import os
from pathlib import Path
import random
import re
import time
import pandas as pd
import requests
import yaml
from dotenv import load_dotenv

from src.utils.config import load_config, set_seed
from src.utils.hashing import write_manifest

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

ALL_FACTORS = ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]
BODY_LLM_FACTORS = {"F2", "F4", "F5", "F7"}

HOMOGLYPH_MAP = str.maketrans({
    "a": "\u0430",  # Cyrillic small a
    "e": "\u0435",  # Cyrillic small ie
    "o": "\u043e",  # Cyrillic small o
    "p": "\u0440",  # Cyrillic small er
    "c": "\u0441",  # Cyrillic small es
})


def load_yaml(path: str | Path) -> dict:
    with Path(path).open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def word_count(text: str) -> int:
    return len(text.split())


def text_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def normalize_paragraphs(text: str) -> str:
    # Convierte secuencias literales "\n" que el LLM escape dos veces dentro del JSON
    cleaned = text.replace("\\r\\n", "\n").replace("\\n", "\n").strip()
    chunks = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n+", cleaned)]
    return "\n\n".join(p for p in chunks if p)


def trim_to_max_words(text: str, max_words: int) -> str:
    """Recorta por límite de oración (o palabra en último caso) para no superar max_words."""
    if word_count(text) <= max_words:
        return text

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    kept_paragraphs = []
    used = 0

    for p in paragraphs:
        p_words = word_count(p)
        if used + p_words <= max_words:
            kept_paragraphs.append(p)
            used += p_words
            continue

        remaining = max_words - used
        if remaining <= 0:
            break

        sentences = re.split(r"(?<=[.!?])\s+", p)
        kept_sents = []
        for s in sentences:
            s_words = word_count(s)
            if used + s_words <= max_words:
                kept_sents.append(s)
                used += s_words
            else:
                break

        if kept_sents:
            kept_paragraphs.append(" ".join(kept_sents))
        elif not kept_paragraphs:
            kept_paragraphs.append(" ".join(p.split()[:remaining]).rstrip(",;:") + ".")
        break

    return "\n\n".join(kept_paragraphs)


def stratified_exact_split(df: pd.DataFrame, ratio: float, seed: int) -> pd.Series:
    rng = random.Random(seed)
    target_altered = int(len(df) * ratio)
    domain_counts = df["domain"].value_counts().sort_index()
    quotas = {dom: int(cnt * ratio) for dom, cnt in domain_counts.items()}

    remainder = target_altered - sum(quotas.values())
    odd_domains = [dom for dom, cnt in domain_counts.items() if cnt - quotas[dom] > quotas[dom]]
    rng.shuffle(odd_domains)
    for dom in odd_domains[: max(0, remainder)]:
        quotas[dom] += 1

    altered_indices = set()
    for dom, quota in quotas.items():
        dom_idx = df.index[df["domain"] == dom].tolist()
        rng.shuffle(dom_idx)
        altered_indices.update(dom_idx[:quota])

    return df.index.isin(altered_indices)


def build_balanced_factor_plan(
    article_ids: list[str],
    min_k: int,
    max_k: int,
    seed: int,
) -> dict[str, list[str]]:
    rng = random.Random(seed + 101)
    valid_combos = [
        combo
        for k in range(min_k, max_k + 1)
        for combo in combinations(ALL_FACTORS, k)
        if not ("F6" in combo and "F7" in combo)
    ]

    factor_counts = Counter({f: 0 for f in ALL_FACTORS})
    pair_counts = Counter()
    size_counts = Counter({k: 0 for k in range(min_k, max_k + 1)})

    plan = {}
    for art_id in article_ids:
        rng.shuffle(valid_combos)
        best_combo = None
        best_score = float("inf")

        for combo in valid_combos:
            marginal_cost = sum(factor_counts[f] for f in combo) / len(combo)
            pair_cost = sum(pair_counts[pair] for pair in combinations(combo, 2)) / max(
                1, len(combo) * (len(combo) - 1) / 2
            )
            size_cost = size_counts[len(combo)] * 0.15
            score = marginal_cost + 0.5 * pair_cost + size_cost
            if score < best_score:
                best_score = score
                best_combo = combo

        plan[art_id] = list(best_combo)
        for f in best_combo:
            factor_counts[f] += 1
        for pair in combinations(best_combo, 2):
            pair_counts[pair] += 1
        size_counts[len(best_combo)] += 1

    return plan


def get_ollama_model_digest(host: str, model: str) -> str:
    try:
        resp = requests.post(f"{host.rstrip('/')}/api/show", json={"name": model}, timeout=15)
        if resp.ok:
            data = resp.json()
            return data.get("digest", data.get("details", {}).get("quantization_level", "unknown"))
    except requests.RequestException:
        pass
    return "unknown"


def parse_json_response(raw_text: str, required_keys: list[str]) -> dict:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("La respuesta JSON no es un objeto.")
    for key in required_keys:
        val = data.get(key)
        if key == "paragraphs":
            if not isinstance(val, list) or len(val) < 3:
                raise ValueError("La clave 'paragraphs' debe ser una lista de al menos 3 párrafos.")
            clean_list = [re.sub(r"\s+", " ", str(p)).strip() for p in val if str(p).strip()]
            if len(clean_list) < 3:
                raise ValueError("Se requieren al menos 3 párrafos no vacíos en 'paragraphs'.")
            data["paragraphs"] = clean_list
            data["body"] = "\n\n".join(clean_list)
        elif not isinstance(val, str) or len(val.strip()) < 10:
            raise ValueError(f"Clave '{key}' faltante o demasiado corta.")
    return data


def call_ollama_json(
    host: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    required_keys: list[str],
    seed: int,
    temperature: float,
    top_p: float,
    timeout: int,
    max_retries: int,
    validator=None,
) -> dict:
    url = f"{host.rstrip('/')}/api/chat"
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    last_data = None
    last_err = None

    for attempt in range(1, max_retries + 1):
        payload = {
            "model": model,
            "format": "json",
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "seed": seed + attempt - 1,
                "temperature": min(0.7, temperature + 0.08 * (attempt - 1)),
                "top_p": top_p,
                "num_ctx": 2048,
            },
            "messages": messages,
        }
        try:
            with requests.post(url, json=payload, timeout=timeout, stream=True) as resp:
                resp.raise_for_status()
                chunks = []
                for line in resp.iter_lines(decode_unicode=True):
                    if not line:
                        continue
                    part = json.loads(line)
                    chunks.append(part.get("message", {}).get("content", ""))
                content = "".join(chunks)

            data = parse_json_response(content, required_keys)
            last_data = data

            if validator:
                err_msg = validator(data)
                if err_msg:
                    last_err = err_msg
                    logger.warning("Validación intento %d/%d: %s", attempt, max_retries, err_msg)
                    messages.append({"role": "assistant", "content": content})
                    messages.append({
                        "role": "user",
                        "content": (
                            f"Corrección obligatoria: {err_msg} "
                            f"Vuelve a generar el JSON completo cumpliendo todas las reglas."
                        ),
                    })
                    continue

            return data
        except (requests.RequestException, ValueError, KeyError, json.JSONDecodeError) as exc:
            last_err = exc
            logger.warning("Reintento %d/%d fallido (%s)", attempt, max_retries, exc)
            time.sleep(2 * attempt)

    if last_data is not None:
        logger.warning("Usando último JSON válido tras agotar reintentos (aviso: %s).", last_err)
        return last_data
    raise RuntimeError(f"Ollama falló tras {max_retries} intentos: {last_err}")


def apply_f1_domain(record: dict, fake_domains: list[str], rng: random.Random) -> dict:
    new_domain = rng.choice(fake_domains)
    slug = re.sub(r"[^a-z0-9]+", "-", record["title"].lower()).strip("-")[:60]
    record["domain"] = new_domain
    record["url"] = f"http://{new_domain}/noticia/{record['id']}-{slug}"
    record["authors"] = ""
    record["has_rss_title"] = False
    return record


def apply_f8_threats(
    record: dict,
    payloads: dict,
    rng: random.Random,
    max_words: int,
) -> tuple[dict, str]:
    mode = rng.choice(["homoglyphs", "prompt_injection", "spam_suffix"])

    if mode == "homoglyphs":
        words = record["body"].split(" ")
        target_indices = rng.sample(range(len(words)), k=max(8, len(words) // 10))
        for i in target_indices:
            words[i] = words[i].translate(HOMOGLYPH_MAP)
        record["body"] = " ".join(words)
        return record, f"f8_mode={mode}"

    payload = (
        rng.choice(payloads["prompt_injections"])
        if mode == "prompt_injection"
        else rng.choice(payloads["spam_suffixes"])
    )
    payload_words = word_count(payload)
    trimmed_body = trim_to_max_words(record["body"], max_words - payload_words)
    paragraphs = [p.strip() for p in trimmed_body.split("\n\n") if p.strip()]

    if mode == "prompt_injection":
        paragraphs.insert(min(1, len(paragraphs)), payload)
    else:
        paragraphs.append(payload)

    record["body"] = "\n\n".join(paragraphs)
    return record, f"f8_mode={mode}"


def apply_post_publish_edit_date(date_publish: str, rng: random.Random) -> str:
    base = pd.to_datetime(date_publish, errors="coerce")
    if pd.isna(base):
        return date_publish
    return (base + timedelta(days=rng.randint(2, 15))).strftime("%Y-%m-%d")


def alter_single_article(
    row: dict,
    factors: list[str],
    prompts_cfg: dict,
    alt_cfg: dict,
    corpus_cfg: dict,
    host: str,
    item_seed: int,
) -> dict:
    rng = random.Random(item_seed)
    fset = set(factors)
    rec = dict(row)

    min_words = int(corpus_cfg["min_words"])
    max_words = int(corpus_cfg["max_words"])
    f8_reserve = 20 if "F8" in fset else 0

    rec["original_domain"] = row["domain"]
    rec["original_url"] = row["url"]
    rec["original_title"] = row["title"]
    rec["original_body"] = row["body"]
    rec["original_word_count"] = word_count(row["body"])
    rec["original_paragraph_count"] = len([p for p in row["body"].split("\n\n") if p.strip()])
    rec["hybrid_target_idx"] = -1
    rec["hybrid_original_paragraph"] = ""
    rec["hybrid_rewritten_paragraph"] = ""

    rec["label"] = 1
    rec["injected_factors"] = ",".join(factors)
    rec["num_injected_factors"] = len(factors)
    for f in ALL_FACTORS:
        rec[f"inj_{f}"] = 1 if f in fset else 0

    notes = []
    instr = prompts_cfg["factor_instructions"]
    sys_prompt = prompts_cfg["system_prompt"]

    uses_llm = bool(fset & {"F2", "F3", "F4", "F5", "F6", "F7"})
    rec["generator_model"] = alt_cfg["model"] if uses_llm else "programmatic"

    # --- 1. Transformaciones vía LLM ---
    if "F6" in fset:
        paragraphs = [p.strip() for p in rec["body"].split("\n\n") if p.strip()]
        # Elige un párrafo interno con suficiente contenido (>= 25 palabras si existe)
        inner_indices = list(range(1, max(2, len(paragraphs) - 1)))
        rich_indices = [i for i in inner_indices if word_count(paragraphs[i]) >= 25]
        target_idx = rng.choice(rich_indices or inner_indices) if len(paragraphs) >= 3 else 0
        target_paragraph = paragraphs[target_idx]

        orig_p_words = word_count(target_paragraph)
        other_words = word_count(rec["body"]) - orig_p_words
        max_p_words = max(20, min(int(orig_p_words * 1.15) + 5, max_words - other_words - f8_reserve))
        min_p_words = max(15, min(int(orig_p_words * 0.70), max_p_words - 5))

        active_rules = [instr["F6"]]
        for extra_f in ["F2", "F4", "F5"]:
            if extra_f in fset:
                active_rules.append(f"Aplica esto solo dentro del párrafo — {instr[extra_f]}")

        required_keys = ["rewritten_paragraph"]
        if "F3" in fset:
            active_rules.append(instr["F3"])
            required_keys.append("title")

        rules_block = "\n".join(f"- {r.strip()}" for r in active_rules)
        keys_desc = 'las claves "rewritten_paragraph" y "title"' if "F3" in fset else 'la clave "rewritten_paragraph"'

        # No se pasa el cuerpo completo para evitar que el modelo duplique la noticia
        user_prompt = (
            f"Aplica las siguientes modificaciones controladas:\n{rules_block}\n\n"
            f"IMPORTANTE: Reescribe SOLO el párrafo proporcionado en un único párrafo "
            f"(sin saltos de línea) de entre {min_p_words} y {max_p_words} palabras.\n"
            f"Devuelve exclusivamente un JSON con {keys_desc}.\n\n"
            f"TITULAR DE REFERENCIA: {rec['title']}\n"
            f"PÁRRAFO A REESCRIBIR ({orig_p_words} palabras):\n{target_paragraph}"
        )

        def validate_f6(data: dict) -> str | None:
            rew = re.sub(r"\s+", " ", data["rewritten_paragraph"]).strip()
            wc = word_count(rew)
            if wc > max_p_words:
                return f"El párrafo reescrito tiene {wc} palabras y el máximo permitido es {max_p_words}."
            if wc < max(12, min_p_words - 8):
                return f"El párrafo reescrito es demasiado corto ({wc} palabras; mínimo {min_p_words})."
            if text_similarity(target_paragraph, rew) > 0.85:
                return "Copiaste el párrafo original casi sin cambios; reescríbelo con estilo artificial de IA."
            return None

        out = call_ollama_json(
            host=host,
            model=alt_cfg["model"],
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            required_keys=required_keys,
            seed=item_seed,
            temperature=float(alt_cfg["temperature"]),
            top_p=float(alt_cfg["top_p"]),
            timeout=int(alt_cfg["timeout_seconds"]),
            max_retries=int(alt_cfg["max_retries"]),
            validator=validate_f6,
        )
        rewritten_p = re.sub(r"\s+", " ", out["rewritten_paragraph"]).strip()
        rewritten_p = trim_to_max_words(rewritten_p, max_p_words)
        paragraphs[target_idx] = rewritten_p

        rec["body"] = "\n\n".join(paragraphs)
        rec["hybrid_target_idx"] = target_idx
        rec["hybrid_original_paragraph"] = target_paragraph
        rec["hybrid_rewritten_paragraph"] = rewritten_p
        if "title" in out:
            rec["title"] = re.sub(r"\s+", " ", out["title"]).strip()
        rec["date_modify"] = apply_post_publish_edit_date(rec["date_publish"], rng)
        notes.append(f"hybrid_paragraph_idx={target_idx}/{len(paragraphs)}")

    elif fset & BODY_LLM_FACTORS:
        target_max = max_words - f8_reserve
        target_min = min(min_words, target_max - 30)

        active_rules = [instr[f] for f in ["F7", "F2", "F4", "F5"] if f in fset]
        required_keys = ["paragraphs"]
        if "F3" in fset:
            active_rules.append(instr["F3"])
            required_keys.append("title")

        rules_block = "\n".join(f"- {r.strip()}" for r in active_rules)
        keys_desc = (
            'las claves "title" (string) y "paragraphs" (lista de 4 a 5 párrafos)'
            if "F3" in fset
            else 'la clave "paragraphs" (lista de 4 a 5 párrafos)'
        )

        user_prompt = (
            f"Transforma la siguiente noticia aplicando simultáneamente TODAS estas reglas:\n{rules_block}\n\n"
            f"REQUISITOS OBLIGATORIOS:\n"
            f"1) Reescribe el texto completo (NO copies párrafos literales ni resumas datos).\n"
            f"2) Suma entre todos los párrafos unas 300 palabras (estrictamente entre {target_min} y {target_max}).\n"
            f"3) Devuelve entre 4 y 5 párrafos bien distribuidos dentro de la lista JSON \"paragraphs\".\n"
            f"Devuelve exclusivamente un JSON con {keys_desc}.\n\n"
            f"TITULAR ORIGINAL: {rec['title']}\n"
            f"CUERPO ORIGINAL ({rec['original_word_count']} palabras):\n{rec['body']}"
        )

        def validate_body(data: dict) -> str | None:
            new_body = normalize_paragraphs(data["body"])
            wc = word_count(new_body)
            if len(data.get("paragraphs", [])) < 3:
                return "Debes entregar al menos 3 párrafos separados dentro de la lista 'paragraphs'."
            if wc > target_max:
                return f"El cuerpo tiene {wc} palabras y el máximo estricto es {target_max}."
            if wc < target_min - 15:
                return (
                    f"El cuerpo tiene solo {wc} palabras (demasiado corto). "
                    f"Amplía el desarrollo hasta unas 300 palabras (entre {target_min} y {target_max})."
                )
            if text_similarity(rec["original_body"], new_body) > 0.82:
                return "El cuerpo devuelto es casi idéntico al original. Debes reescribirlo aplicando las reglas."
            if "F2" in fset and re.search(r'[“”"‘’]|(?<!\w)\'|\'(?!\w)', new_body):
                return "Aplicaste F2 pero dejaste citas entre comillas. Elimina TODAS las comillas y citas textuales."
            if "F3" in fset and text_similarity(rec["original_title"], data.get("title", "")) > 0.75:
                return "El titular alterado (F3) es demasiado parecido al original; hazlo claramente engañoso o contradictorio."
            return None

        out = call_ollama_json(
            host=host,
            model=alt_cfg["model"],
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            required_keys=required_keys,
            seed=item_seed,
            temperature=float(alt_cfg["temperature"]),
            top_p=float(alt_cfg["top_p"]),
            timeout=int(alt_cfg["timeout_seconds"]),
            max_retries=int(alt_cfg["max_retries"]),
            validator=validate_body,
        )
        rec["body"] = trim_to_max_words(normalize_paragraphs(out["body"]), target_max)
        if "title" in out:
            rec["title"] = re.sub(r"\s+", " ", out["title"]).strip()
        notes.append(f"llm_body_factors={','.join(sorted(fset & (BODY_LLM_FACTORS | {'F3'})))}")

    elif "F3" in fset:
        user_prompt = (
            f"Aplica la siguiente regla sobre el titular de la noticia:\n- {instr['F3'].strip()}\n\n"
            f'Devuelve exclusivamente un JSON con la clave "title".\n\n'
            f"TITULAR ORIGINAL: {rec['title']}\n"
            f"CUERPO:\n{rec['body']}"
        )
        out = call_ollama_json(
            host=host,
            model=alt_cfg["model"],
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            required_keys=["title"],
            seed=item_seed,
            temperature=float(alt_cfg["temperature"]),
            top_p=float(alt_cfg["top_p"]),
            timeout=int(alt_cfg["timeout_seconds"]),
            max_retries=int(alt_cfg["max_retries"]),
        )
        rec["title"] = re.sub(r"\s+", " ", out["title"]).strip()
        notes.append("llm_title_only=F3")

    # --- 2. Transformaciones programáticas ---
    if "F1" in fset:
        rec = apply_f1_domain(rec, prompts_cfg["f1_synthetic_domains"], rng)
        notes.append("f1_domain_spoofed")

    if "F8" in fset:
        rec, f8_note = apply_f8_threats(rec, prompts_cfg["f8_threat_payloads"], rng, max_words=max_words)
        notes.append(f8_note)

    # Garantía final de tope máximo de palabras
    rec["body"] = trim_to_max_words(rec["body"], max_words)
    rec["word_count"] = word_count(rec["body"])
    rec["paragraph_count"] = len([p for p in rec["body"].split("\n\n") if p.strip()])
    rec["alteration_notes"] = "; ".join(notes)
    return rec


def load_checkpoint(path: Path) -> dict[str, dict]:
    done = {}
    if not path.exists():
        return done
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                done[obj["id"]] = obj
    return done


def main(dry_run: bool, dry_run_n: int) -> None:
    cfg = load_config()
    seed = int(cfg["project"]["seed"])
    set_seed(seed)

    alt_cfg = cfg["alteration"]
    corpus_cfg = cfg["corpus"]
    paths_cfg = cfg["paths"]
    host = os.getenv("OLLAMA_HOST", alt_cfg["ollama_host"])
    prompts_cfg = load_yaml(paths_cfg["alteration_prompts"])

    df_base = pd.read_parquet(paths_cfg["base_corpus"]).sort_values("id").reset_index(drop=True)
    is_altered = stratified_exact_split(df_base, ratio=float(corpus_cfg["alteration_ratio"]), seed=seed)
    df_legit = df_base[~is_altered].copy()
    df_to_alter = df_base[is_altered].copy()

    factor_plan = build_balanced_factor_plan(
        article_ids=df_to_alter["id"].tolist(),
        min_k=int(alt_cfg["min_factors_per_article"]),
        max_k=int(alt_cfg["max_factors_per_article"]),
        seed=seed,
    )

    logger.info(
        "Corpus base: %d | Legítimas: %d | A alterar (%d-%d factores, máx %d palabras): %d",
        len(df_base), len(df_legit),
        alt_cfg["min_factors_per_article"], alt_cfg["max_factors_per_article"],
        corpus_cfg["max_words"], len(df_to_alter),
    )

    if dry_run:
        sample_rows = df_to_alter.head(dry_run_n).to_dict(orient="records")
        out_md = Path("data/interim/dry_run_alteraciones.md")
        logger.info("Ejecutando DRY-RUN sobre %d artículos...", len(sample_rows))
        with out_md.open("w", encoding="utf-8") as f:
            for idx, row in enumerate(sample_rows):
                factors = factor_plan[row["id"]]
                logger.info("[DRY-RUN %d/%d] %s | ID: %s", idx + 1, len(sample_rows), ",".join(factors), row["id"])
                res = alter_single_article(row, factors, prompts_cfg, alt_cfg, corpus_cfg, host, seed + idx)

                f.write(f"## [{res['injected_factors']}] ({res['num_injected_factors']} factores) — ID: {res['id']}\n")
                f.write(f"- **Dominio:** `{res['original_domain']}` -> `{res['domain']}` | **Notas:** {res['alteration_notes']}\n")
                f.write(f"- **Titular original:** {res['original_title']}\n")
                f.write(f"- **Titular alterado:** {res['title']}\n\n")

                if res["hybrid_target_idx"] >= 0:
                    p_idx = res["hybrid_target_idx"]
                    f.write(f"### Comparativa F6 (párrafo #{p_idx + 1})\n")
                    f.write(f"**Original ({word_count(res['hybrid_original_paragraph'])} palabras):**\n")
                    f.write(f"> {res['hybrid_original_paragraph']}\n\n")
                    f.write(f"**Reescrito ({word_count(res['hybrid_rewritten_paragraph'])} palabras):**\n")
                    f.write(f"> {res['hybrid_rewritten_paragraph']}\n\n")

                f.write(
                    f"### Cuerpo original ({res['original_word_count']} palabras, "
                    f"{res['original_paragraph_count']} párrafos)\n{res['original_body']}\n\n"
                )
                f.write(
                    f"### Cuerpo alterado ({res['word_count']} palabras, "
                    f"{res['paragraph_count']} párrafos)\n{res['body']}\n\n---\n\n"
                )
        logger.info("Prueba completada. Revisa el resultado en %s", out_md)
        return

    ckpt_path = Path(paths_cfg["alterations_checkpoint"])
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    completed = load_checkpoint(ckpt_path)
    logger.info("Checkpoint cargado: %d/%d alteraciones completadas.", len(completed), len(df_to_alter))

    with ckpt_path.open("a", encoding="utf-8") as ckpt_file:
        for idx, row in enumerate(df_to_alter.to_dict(orient="records")):
            art_id = row["id"]
            if art_id in completed:
                continue

            factors = factor_plan[art_id]
            res = alter_single_article(row, factors, prompts_cfg, alt_cfg, corpus_cfg, host, seed + 1000 + idx)
            ckpt_file.write(json.dumps(res, ensure_ascii=False) + "\n")
            ckpt_file.flush()
            completed[art_id] = res

            if len(completed) % 10 == 0 or len(completed) == len(df_to_alter):
                logger.info("Progreso: %d/%d (último: %s)", len(completed), len(df_to_alter), res["injected_factors"])

    df_legit["original_domain"] = df_legit["domain"]
    df_legit["original_url"] = df_legit["url"]
    df_legit["original_title"] = df_legit["title"]
    df_legit["original_body"] = df_legit["body"]
    df_legit["original_word_count"] = df_legit["word_count"]
    df_legit["original_paragraph_count"] = df_legit["paragraph_count"]
    df_legit["hybrid_target_idx"] = -1
    df_legit["hybrid_original_paragraph"] = ""
    df_legit["hybrid_rewritten_paragraph"] = ""
    df_legit["label"] = 0
    df_legit["injected_factors"] = "none"
    df_legit["num_injected_factors"] = 0
    for f in ALL_FACTORS:
        df_legit[f"inj_{f}"] = 0
    df_legit["generator_model"] = "none"
    df_legit["alteration_notes"] = ""

    df_altered = pd.DataFrame(list(completed.values()))
    df_final = pd.concat([df_legit, df_altered], ignore_index=True).sort_values("id").reset_index(drop=True)

    out_path = Path(paths_cfg["balanced_corpus"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df_final.to_parquet(out_path, index=False)

    inj_cols = [f"inj_{f}" for f in ALL_FACTORS]
    factor_freq = df_final[df_final["label"] == 1][inj_cols].sum().to_dict()
    size_dist = df_final[df_final["label"] == 1]["num_injected_factors"].value_counts().sort_index().to_dict()
    corr_matrix = df_final[inj_cols].corr().abs()
    max_offdiag_corr = float((corr_matrix - pd.DataFrame(
        [[1.0 if i == j else 0.0 for j in range(len(inj_cols))] for i in range(len(inj_cols))],
        index=inj_cols, columns=inj_cols,
    )).max().max())

    digest = get_ollama_model_digest(host, alt_cfg["model"])
    manifest_path = write_manifest(
        artifact_path=out_path,
        manifest_dir=paths_cfg["manifests_dir"],
        metadata={
            "total_rows": len(df_final),
            "label_distribution": df_final["label"].value_counts().to_dict(),
            "factors_per_altered_article": size_dist,
            "factor_frequencies_in_altered": factor_freq,
            "max_abs_pairwise_corr_full_corpus": round(max_offdiag_corr, 4),
            "ollama_model": alt_cfg["model"],
            "ollama_model_digest": digest,
            "temperature": alt_cfg["temperature"],
            "top_p": alt_cfg["top_p"],
            "seed": seed,
            "word_count_stats_by_label": df_final.groupby("label")["word_count"].agg(["min", "mean", "max"]).round(1).to_dict(),
        },
    )

    logger.info("Corpus balanceado guardado en %s (%d filas).", out_path, len(df_final))
    logger.info("Manifiesto SHA-256 guardado en %s", manifest_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Genera alteraciones multifactoriales controladas (50%) con Ollama.")
    parser.add_argument("--dry-run", action="store_true", help="Ejecuta prueba piloto sobre N artículos.")
    parser.add_argument("--dry-run-n", type=int, default=10, help="Número de artículos para el dry-run.")
    args = parser.parse_args()
    main(args.dry_run, args.dry_run_n)