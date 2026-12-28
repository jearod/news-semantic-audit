import argparse
from collections import Counter
import logging
from pathlib import Path
import pandas as pd
import tldextract
from datasets import load_dataset

from src.utils.config import load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)


def extract_root_domain(url: str) -> str:
    ext = tldextract.extract(url)
    if not ext.domain or not ext.suffix:
        return ""
    return f"{ext.domain}.{ext.suffix}".lower()


def main(sample_size: int) -> None:
    cfg = load_config()
    corpus_cfg = cfg["corpus"]

    logger.info("Conectando en streaming a %s (%s)...", corpus_cfg["hf_repo"], corpus_cfg["data_files"])
    ds = load_dataset(
        corpus_cfg["hf_repo"],
        data_files=corpus_cfg["data_files"],
        split="train",
        streaming=True,
    )

    domain_counts = Counter()
    valid_domain_counts = Counter()
    min_w, max_w = corpus_cfg["min_words"], corpus_cfg["max_words"]

    for idx, row in enumerate(ds):
        if idx == 0:
            logger.info("Columnas detectadas: %s", list(row.keys()))
            preview = {k: str(v)[:100] for k, v in row.items()}
            logger.info("Primer registro (muestra): %s", preview)

        url = (row.get("url") or "").strip()
        title = (row.get("title") or "").strip()
        body = (row.get("maintext") or "").strip()
        date_pub = (row.get("date_publish") or "").strip()

        domain = extract_root_domain(url)
        if not domain:
            continue

        domain_counts[domain] += 1

        n_words = len(body.split())
        n_paragraphs = len([p for p in body.split("\n") if len(p.split()) >= 15])
        if title and date_pub and (min_w <= n_words <= max_w) and n_paragraphs >= 3:
            valid_domain_counts[domain] += 1

        if (idx + 1) % 5000 == 0:
            logger.info("Procesados %d registros...", idx + 1)
        if idx + 1 >= sample_size:
            break

    out_path = Path("reports/tables/ccnews_domains_sample.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    rows = [
        {"domain": dom, "total_seen": cnt, "valid_articles": valid_domain_counts[dom]}
        for dom, cnt in domain_counts.most_common(100)
    ]
    df_out = pd.DataFrame(rows)
    df_out.to_csv(out_path, index=False)

    logger.info("Reporte guardado en %s", out_path)
    print("\nTop 30 dominios (artículos que cumplen longitud y >=3 párrafos):")
    print(df_out.sort_values("valid_articles", ascending=False).head(30).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Explora dominios en español de CC-News.")
    parser.add_argument("--sample-size", type=int, default=25000, help="Número de registros a inspeccionar.")
    args = parser.parse_args()
    main(args.sample_size)