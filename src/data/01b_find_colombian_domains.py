import argparse
from collections import Counter
import logging
from pathlib import Path
import pandas as pd
import tldextract
from datasets import load_dataset
from dotenv import load_dotenv

from src.utils.config import load_config

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

# Principales medios colombianos con dominio .com / .org (los .co se capturan automáticamente)

def extract_root_domain(url: str) -> tuple[str, str]:
    ext = tldextract.extract(url)
    if not ext.domain or not ext.suffix:
        return "", ""
    return f"{ext.domain}.{ext.suffix}".lower(), ext.suffix.lower()


def main(max_rows: int) -> None:
    cfg = load_config()
    corpus_cfg = cfg["corpus"]
    min_w, max_w = corpus_cfg["min_words"], corpus_cfg["max_words"]

    ds = load_dataset(
        corpus_cfg["hf_repo"],
        revision=corpus_cfg.get("hf_revision"),
        data_files=corpus_cfg["data_files"],
        split="train",
        streaming=True,
    )

    seen_co = Counter()
    valid_co = Counter()

    for idx, row in enumerate(ds, start=1):
        url = str(row.get("url") or "").strip()
        domain, suffix = extract_root_domain(url)
        if not domain:
            continue

        # Filtro rápido de red: solo dominios .co o candidatos colombianos .com
        is_colombian = suffix.endswith(".co") or suffix == "co"
        if is_colombian and (row.get("fasttext_language") or row.get("language")) == "es":
            seen_co[domain] += 1
            title = str(row.get("title") or "").strip()
            body = str(row.get("maintext") or "").strip()
            date_pub = row.get("date_publish_final") or row.get("date_publish")

            n_words = len(body.split())
            n_paragraphs = len([p for p in body.splitlines() if len(p.split()) >= 15])
            if title and date_pub is not None and (min_w <= n_words <= max_w) and n_paragraphs >= 3:
                valid_co[domain] += 1

        if idx % 50000 == 0:
            logger.info("Escaneados %d registros | Dominios CO detectados: %d", idx, len(seen_co))
        if idx >= max_rows:
            break

    rows = [
        {"domain": dom, "total_seen": cnt, "valid_articles": valid_co[dom]}
        for dom, cnt in seen_co.most_common()
    ]
    df = pd.DataFrame(rows).sort_values("valid_articles", ascending=False)

    out_path = Path("reports/tables/ccnews_2021_colombia_domains.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False)

    logger.info("Reporte guardado en %s", out_path)
    print("\nMedios colombianos encontrados en 2021:")
    print(df.head(30).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Busca medios colombianos en CC-News 2021.")
    parser.add_argument("--max-rows", type=int, default=300000, help="Máximo de registros a escanear.")
    args = parser.parse_args()
    main(args.max_rows)