"""
Fase 3: Construcción de submuestra estratificada y balanceada para la encuesta (H1).

Genera 8 bloques de 4 noticias (32 artículos únicos: 16 legítimas, 16 alteradas):
- Filtra artículos con >= 250 palabras (excluye outliers cortos de Fase 2).
- Balancea dominios originales, frecuencia global de F1-F8 y cobertura por bloque.
- Contrabalancea el orden de presentación (posición 1..4) para evitar sesgo de fatiga.
- Separa la clave privada (survey_sample_32.parquet) del payload ciego (survey_payload.json).
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

FACTOR_COLS = [f"inj_F{i}" for i in range(1, 9)]
N_BLOCKS = 8
ARTICLES_PER_BLOCK = 4
MIN_SURVEY_WORDS = 250

# 4 permutaciones balanceadas (x2 = 8 bloques):
# cada posición (1..4) recibe exactamente 4 legítimas (0) y 4 alteradas (1),
# sin repetir dos veces la misma clase al inicio.
ORDER_PATTERNS = [
    [0, 1, 0, 1],
    [1, 0, 1, 0],
    [0, 1, 1, 0],
    [1, 0, 0, 1],
    [0, 1, 0, 1],
    [1, 0, 1, 0],
    [0, 1, 1, 0],
    [1, 0, 0, 1],
]


def load_seed(config_path: Path = Path("configs/config.yaml")) -> int:
    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        return int(cfg.get("project", {}).get("seed", 42))
    return 42


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def format_author(row: pd.Series) -> str:
    for col in ("authors", "author", "byline"):
        if col in row.index:
            val = row[col]
            if isinstance(val, (list, np.ndarray)):
                cleaned = [str(x).strip() for x in val if str(x).strip() and str(x).lower() != "nan"]
                if cleaned:
                    return ", ".join(cleaned)
            elif pd.notna(val):
                s = str(val).strip()
                if s and s not in ("[]", "None", "nan"):
                    return s
    return "No especificado"


def format_date(row: pd.Series, col: str, default: str) -> str:
    if col in row.index and pd.notna(row[col]):
        s = str(row[col]).strip()
        if s and s.lower() not in ("none", "nat", "nan"):
            return s[:19].replace("T", " ")
    return default


def stratified_sample_legit(legit_df: pd.DataFrame, n: int, rng: np.random.Generator) -> pd.DataFrame:
    """Selección estratificada proporcional por dominio (método de restos mayores)."""
    counts = legit_df["original_domain"].value_counts()
    exact = counts * (n / counts.sum())
    quotas = np.floor(exact).astype(int)
    remainder = n - int(quotas.sum())
    if remainder > 0:
        frac = (exact - quotas).sort_values(ascending=False)
        for dom in frac.index[:remainder]:
            quotas[dom] += 1

    parts = []
    for dom, q in quotas.items():
        if q <= 0:
            continue
        sub = legit_df[legit_df["original_domain"] == dom]
        idx = rng.choice(sub.index.to_numpy(), size=int(q), replace=False)
        parts.append(legit_df.loc[idx])
    return pd.concat(parts, ignore_index=True)


def select_balanced_altered(
    alt_df: pd.DataFrame,
    target_domain_counts: pd.Series,
    n: int,
    rng: np.random.Generator,
    n_trials: int = 6000,
) -> pd.DataFrame:
    """Busca un conjunto de n alteradas con balance en F1..F8 y dominios."""
    indices = alt_df.index.to_numpy()
    factor_mat = alt_df[FACTOR_COLS].to_numpy()
    domains = alt_df["original_domain"].to_numpy()
    target_dom_dict = target_domain_counts.to_dict()

    best_score = float("inf")
    best_pos = None

    for _ in range(n_trials):
        pos = rng.choice(len(indices), size=n, replace=False)
        f_counts = factor_mat[pos].sum(axis=0)
        # Penalización fuerte si algún factor aparece poco (<6) o demasiado (>9)
        range_pen = float(f_counts.max() - f_counts.min()) * 3.0
        var_pen = float(np.var(f_counts)) * 2.0
        bound_pen = float(np.sum((f_counts < 6) | (f_counts > 9))) * 25.0

        # Ajuste suave a la distribución de dominios de las legítimas
        dom_vals, dom_cnts = np.unique(domains[pos], return_counts=True)
        dom_map = dict(zip(dom_vals, dom_cnts))
        all_doms = set(target_dom_dict) | set(dom_map)
        dom_pen = sum(abs(dom_map.get(d, 0) - target_dom_dict.get(d, 0)) for d in all_doms) * 0.6

        score = range_pen + var_pen + bound_pen + dom_pen
        if score < best_score:
            best_score = score
            best_pos = pos

    return alt_df.iloc[best_pos].reset_index(drop=True)


def assign_to_blocks(
    legit_16: pd.DataFrame,
    alt_16: pd.DataFrame,
    rng: np.random.Generator,
    n_trials: int = 4000,
) -> pd.DataFrame:
    """Empareja 2 legítimas + 2 alteradas por bloque maximizando diversidad de factores y dominios."""
    leg_doms = legit_16["original_domain"].to_numpy()
    alt_doms = alt_16["original_domain"].to_numpy()
    alt_fmat = alt_16[FACTOR_COLS].to_numpy()

    best_score = float("inf")
    best_leg_perm = None
    best_alt_perm = None

    for _ in range(n_trials):
        lp = rng.permutation(len(legit_16))
        ap = rng.permutation(len(alt_16))
        score = 0.0
        for b in range(N_BLOCKS):
            l_idx = lp[2 * b : 2 * b + 2]
            a_idx = ap[2 * b : 2 * b + 2]

            # Maximizar factores distintos cubiertos en cada bloque (ideal 6-8)
            block_factors = alt_fmat[a_idx].sum(axis=0)
            distinct_factors = int(np.sum(block_factors > 0))
            overlap_factors = int(np.sum(block_factors == 2))
            score += (8 - distinct_factors) * 2.5 + overlap_factors * 1.2

            # Evitar repetir el mismo dominio original dentro del mismo bloque
            b_doms = list(leg_doms[l_idx]) + list(alt_doms[a_idx])
            dup_doms = len(b_doms) - len(set(b_doms))
            score += dup_doms * 4.0

        if score < best_score:
            best_score = score
            best_leg_perm = lp
            best_alt_perm = ap

    patterns = ORDER_PATTERNS.copy()
    rng.shuffle(patterns)

    rows = []
    for b in range(N_BLOCKS):
        block_id = b + 1
        l_pair = [legit_16.iloc[best_leg_perm[2 * b]], legit_16.iloc[best_leg_perm[2 * b + 1]]]
        a_pair = [alt_16.iloc[best_alt_perm[2 * b]], alt_16.iloc[best_alt_perm[2 * b + 1]]]
        l_ptr, a_ptr = 0, 0

        for pos_idx, cls in enumerate(patterns[b], start=1):
            if cls == 0:
                rec = l_pair[l_ptr].copy()
                l_ptr += 1
            else:
                rec = a_pair[a_ptr].copy()
                a_ptr += 1
            rec["block_id"] = block_id
            rec["position_in_block"] = pos_idx
            rec["survey_code"] = f"B{block_id}-N{pos_idx}"
            rows.append(rec)

    return pd.DataFrame(rows).reset_index(drop=True)


def export_outputs(sample_df: pd.DataFrame, seed: int) -> None:
    interim_dir = Path("data/interim")
    manifest_dir = Path("data/manifests")
    interim_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)

    # 1. Clave privada completa (.parquet) con ground truth
    parquet_path = interim_dir / "survey_sample_32.parquet"
    sample_df.to_parquet(parquet_path, index=False)

    # 2. Payload CIEGO en JSON para Google Apps Script (sin label ni inj_F*)
    blocks_payload = []
    for b in range(1, N_BLOCKS + 1):
        sub = sample_df[sample_df["block_id"] == b].sort_values("position_in_block")
        articles = []
        for _, row in sub.iterrows():
            pub_date = format_date(row, "date_publish", "2021")
            mod_date = format_date(row, "date_modify", "Sin ediciones posteriores")
            if mod_date == pub_date:
                mod_date = "Sin ediciones posteriores"

            articles.append(
                {
                    "survey_code": row["survey_code"],
                    "position": int(row["position_in_block"]),
                    "domain": str(row["domain"]),
                    "author": format_author(row),
                    "date_publish": pub_date,
                    "date_modify": mod_date,
                    "title": str(row["title"]).strip(),
                    "body": str(row["body"]).strip(),
                }
            )
        blocks_payload.append({"block_id": b, "articles": articles})

    json_path = interim_dir / "survey_payload.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "study_title": "Evaluación de Calidad y Credibilidad en Noticias Digitales",
                "n_blocks": N_BLOCKS,
                "articles_per_block": ARTICLES_PER_BLOCK,
                "blocks": blocks_payload,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    # 3. Vista previa en Markdown para inspección humana antes de crear los Forms
    md_path = interim_dir / "survey_sample_preview.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Vista previa de submuestra de encuesta (8 bloques x 4 noticias)\n\n")
        for b in range(1, N_BLOCKS + 1):
            sub = sample_df[sample_df["block_id"] == b].sort_values("position_in_block")
            f.write(f"## Bloque {b}\n\n")
            for _, r in sub.iterrows():
                tag = "LEGÍTIMA" if r["label"] == 0 else f"ALTERADA ({r['injected_factors']})"
                f.write(
                    f"### {r['survey_code']} — [{tag}] | {r['word_count']} palabras\n"
                    f"- **Dominio visible:** `{r['domain']}` *(original: `{r['original_domain']}`)*\n"
                    f"- **Autor:** {format_author(r)}\n"
                    f"- **Publicación:** {format_date(r, 'date_publish', '2021')} | "
                    f"**Modificación:** {format_date(r, 'date_modify', 'Sin ediciones posteriores')}\n"
                    f"- **Titular:** {r['title']}\n\n"
                    f"{r['body']}\n\n---\n\n"
                )

    # 4. Manifiesto SHA-256 versionable en Git
    alt_sub = sample_df[sample_df["label"] == 1]
    pos_balance = pd.crosstab(sample_df["position_in_block"], sample_df["label"]).to_dict()
    manifest = {
        "artifact": str(parquet_path),
        "sha256": sha256_file(parquet_path),
        "payload_json_sha256": sha256_file(json_path),
        "size_bytes": parquet_path.stat().st_size,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "metadata": {
            "seed": seed,
            "n_blocks": N_BLOCKS,
            "articles_per_block": ARTICLES_PER_BLOCK,
            "total_articles": int(len(sample_df)),
            "min_word_filter": MIN_SURVEY_WORDS,
            "label_distribution": {str(k): int(v) for k, v in sample_df["label"].value_counts().items()},
            "word_count_by_label": sample_df.groupby("label")["word_count"].agg(["min", "mean", "max"]).round(1).to_dict(),
            "factor_frequencies_in_altered": {col: int(alt_sub[col].sum()) for col in FACTOR_COLS},
            "domain_distribution": {str(k): int(v) for k, v in sample_df["original_domain"].value_counts().items()},
            "position_label_balance": {str(cls): {str(p): int(c) for p, c in d.items()} for cls, d in pos_balance.items()},
        },
    }
    manifest_path = manifest_dir / "survey_sample.manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    logger.info("Clave privada guardada en: %s", parquet_path)
    logger.info("Payload ciego para Apps Script guardado en: %s", json_path)
    logger.info("Vista previa Markdown guardada en: %s", md_path)
    logger.info("Manifiesto SHA-256 guardado en: %s", manifest_path)


def main() -> None:
    seed = load_seed()
    rng = np.random.default_rng(seed)

    corpus_path = Path("data/interim/corpus_balanceado_50_50.parquet")
    df = pd.read_parquet(corpus_path)
    pool = df[df["word_count"] >= MIN_SURVEY_WORDS].copy()
    logger.info("Corpus elegible (>= %d palabras): %d artículos.", MIN_SURVEY_WORDS, len(pool))

    n_per_class = (N_BLOCKS * ARTICLES_PER_BLOCK) // 2
    legit_16 = stratified_sample_legit(pool[pool["label"] == 0], n=n_per_class, rng=rng)
    alt_16 = select_balanced_altered(
        pool[pool["label"] == 1],
        target_domain_counts=legit_16["original_domain"].value_counts(),
        n=n_per_class,
        rng=rng,
    )

    sample_df = assign_to_blocks(legit_16, alt_16, rng=rng)
    export_outputs(sample_df, seed=seed)

    # Resumen rápido en consola
    alt_s = sample_df[sample_df["label"] == 1]
    logger.info("Factores en las 16 alteradas:\n%s", alt_s[FACTOR_COLS].sum().to_string())
    logger.info("Balance posición x clase:\n%s", pd.crosstab(sample_df["position_in_block"], sample_df["label"]).to_string())


if __name__ == "__main__":
    main()