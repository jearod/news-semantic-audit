import hashlib
import logging
from pathlib import Path
import re
import pandas as pd
import tldextract
from datasets import load_dataset
from dotenv import load_dotenv

from src.utils.config import load_config, set_seed
from src.utils.hashing import write_manifest

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)


def load_whitelist(path: str | Path) -> set[str]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"No se encontró la lista blanca de dominios en: {p}")
    domains = {
        line.strip().lower()
        for line in p.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    if not domains:
        raise ValueError("La lista blanca de dominios está vacía.")
    return domains


def extract_root_domain(url: str) -> str:
    ext = tldextract.extract(url)
    return f"{ext.domain}.{ext.suffix}".lower() if (ext.domain and ext.suffix) else ""


def clean_paragraphs(text: str) -> list[str]:
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in text.splitlines()]
    return [p for p in paragraphs if len(p.split()) >= 15]


def parse_publish_date(raw_date, year_min: int, year_max: int) -> str | None:
    if raw_date is None:
        return None
    ts = pd.to_datetime(raw_date, errors="coerce", utc=True)
    if pd.isna(ts) or not (year_min <= ts.year <= year_max):
        return None
    return ts.strftime("%Y-%m-%d")


def format_optional_date(raw_date) -> str | None:
    if raw_date is None:
        return None
    ts = pd.to_datetime(raw_date, errors="coerce", utc=True)
    return None if pd.isna(ts) else ts.strftime("%Y-%m-%d")


def main() -> None:
    cfg = load_config()
    set_seed(cfg["project"]["seed"])

    corpus_cfg = cfg["corpus"]
    paths_cfg = cfg["paths"]

    whitelist = load_whitelist(paths_cfg["domains_whitelist"])
    max_per_domain = int(corpus_cfg["max_per_domain"])
    max_scanned = corpus_cfg.get("max_scanned")
    min_words = int(corpus_cfg["min_words"])
    max_words = int(corpus_cfg["max_words"])
    year_min = int(corpus_cfg["year_min"])
    year_max = int(corpus_cfg["year_max"])

    logger.info(
        "Iniciando extracción | Dominios: %d | Tope/dominio: %d | Años: %d-%d",
        len(whitelist), max_per_domain, year_min, year_max,
    )

    ds = load_dataset(
        corpus_cfg["hf_repo"],
        revision=corpus_cfg.get("hf_revision"),
        data_files=corpus_cfg["data_files"],
        split="train",
        streaming=True,
    )

    records = []
    domain_counts = {d: 0 for d in whitelist}
    seen_titles = set()
    seen_bodies = set()
    scanned = 0

    for row in ds:
        scanned += 1
        if max_scanned and scanned > int(max_scanned):
            logger.warning("Límite max_scanned (%d) alcanzado.", max_scanned)
            break

        if scanned % 100000 == 0:
            active = sum(1 for c in domain_counts.values() if c > 0)
            logger.info(
                "Escaneados %d registros | Válidos: %d | Dominios con datos: %d/%d",
                scanned, len(records), active, len(whitelist),
            )

        url = str(row.get("url") or "").strip()
        domain = extract_root_domain(url)
        if domain not in whitelist or domain_counts[domain] >= max_per_domain:
            continue

        if (row.get("fasttext_language") or row.get("language")) != "es":
            continue

        date_str = parse_publish_date(
            row.get("date_publish_final") or row.get("date_publish"),
            year_min,
            year_max,
        )
        if not date_str:
            continue

        title = re.sub(r"\s+", " ", str(row.get("title") or "")).strip()
        raw_body = str(row.get("maintext") or "").strip()
        if not (title and raw_body) or len(title.split()) < 5:
            continue

        paragraphs = clean_paragraphs(raw_body)
        if len(paragraphs) < 3:
            continue

        body = "\n\n".join(paragraphs)
        n_words = len(body.split())
        if not (min_words <= n_words <= max_words):
            continue

        title_hash = hashlib.md5(title.lower().encode("utf-8")).hexdigest()
        body_hash = hashlib.md5(body[:500].lower().encode("utf-8")).hexdigest()
        if title_hash in seen_titles or body_hash in seen_bodies:
            continue

        seen_titles.add(title_hash)
        seen_bodies.add(body_hash)

        authors = row.get("authors") or []
        authors_str = (
            "; ".join(str(a).strip() for a in authors if str(a).strip())
            if isinstance(authors, list)
            else str(authors).strip()
        )

        records.append({
            "id": title_hash[:12],
            "url": url,
            "domain": domain,
            "date_publish": date_str,
            "date_modify": format_optional_date(row.get("date_modify")),
            "authors": authors_str,
            "has_rss_title": bool(row.get("title_rss")),
            "description": re.sub(r"\s+", " ", str(row.get("description") or "")).strip(),
            "title": title,
            "body": body,
            "word_count": n_words,
            "paragraph_count": len(paragraphs),
            "label": 0,
            "injected_factors": "none",
        })
        domain_counts[domain] += 1

        if all(c >= max_per_domain for c in domain_counts.values()):
            logger.info("Cupo máximo alcanzado para todos los dominios.")
            break

    if not records:
        logger.warning("No se recolectó ningún artículo con los filtros actuales.")
        return

    df = pd.DataFrame(records).sort_values("id").reset_index(drop=True)
    out_path = Path(paths_cfg["base_corpus"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out_path, index=False)

    manifest_path = write_manifest(
        artifact_path=out_path,
        manifest_dir=paths_cfg["manifests_dir"],
        metadata={
            "hf_repo": corpus_cfg["hf_repo"],
            "hf_revision": corpus_cfg.get("hf_revision"),
            "data_files": corpus_cfg["data_files"],
            "rows_saved": len(df),
            "rows_scanned": scanned,
            "domains_distribution": df["domain"].value_counts().to_dict(),
            "domains_with_zero": sorted(d for d, c in domain_counts.items() if c == 0),
            "date_min": df["date_publish"].min(),
            "date_max": df["date_publish"].max(),
            "filters": {
                "year_min": year_min,
                "year_max": year_max,
                "min_words": min_words,
                "max_words": max_words,
                "min_paragraphs": 3,
            },
        },
    )

    logger.info("Corpus base guardado en %s (%d filas).", out_path, len(df))
    logger.info("Manifiesto SHA-256 escrito en %s", manifest_path)
    print("\nDistribución final por dominio:")
    print(df["domain"].value_counts().to_string())

    missing = sorted(d for d, c in domain_counts.items() if c == 0)
    if missing:
        print(f"\nDominios sin artículos válidos en 2021 ({len(missing)}): {', '.join(missing)}")


if __name__ == "__main__":
    main()