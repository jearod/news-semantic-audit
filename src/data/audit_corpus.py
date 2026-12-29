import json, re, pandas as pd

df = pd.read_parquet("data/interim/corpus_balanceado_50_50.parquet")
alt = df[df["label"] == 1]

print("=== 1. BALANCE GENERAL ===")
print(df["label"].value_counts().to_string())

print("\n=== 2. PALABRAS POR CLASE ===")
print(df.groupby("label")["word_count"].agg(["min", "mean", "median", "max"]).round(1))
print("Alteradas < 220 palabras:", (alt["word_count"] < 220).sum())
print("Alteradas > 360 palabras:", (alt["word_count"] > 360).sum())

print("\n=== 3. PARRAFOS POR CLASE ===")
print(df.groupby("label")["paragraph_count"].agg(["min", "mean", "max"]).round(1))
print("Alteradas con 1 solo parrafo:", (alt["paragraph_count"] == 1).sum())

print("\n=== 4. INTEGRIDAD DE FACTORES Y FIDELIDAD F2 ===")
inj = [f"inj_F{i}" for i in range(1, 9)]
print(alt[inj].sum().to_string())
print("Conflicto F6+F7 (debe ser 0):", ((alt["inj_F6"] == 1) & (alt["inj_F7"] == 1)).sum())

pat = "[" + chr(34) + "“”‘’]|(?:\\s|^)" + chr(39) + "|" + chr(39) + "(?:\\s|$|[.,;:])"
f2 = alt[(alt["inj_F2"] == 1) & (alt["inj_F6"] == 0)]
f2_q = f2["body"].apply(lambda t: bool(re.search(pat, t))).sum()
print(f"F2 (sin F6) con comillas residuales: {f2_q}/{len(f2)}")

print("\n=== 5. ALTERADAS < 220 PALABRAS ===")
short = alt[alt["word_count"] < 220][["id", "word_count", "injected_factors", "alteration_notes"]]
print(short.to_string(index=False) if len(short) else "Ninguna")

print("\n=== 6. ESTRATIFICACION POR DOMINIO ORIGINAL ===")
print(pd.crosstab(df["original_domain"], df["label"]))

print("\n=== 7. MANIFIESTO SHA-256 ===")
with open("data/manifests/corpus_balanceado_50_50.manifest.json", encoding="utf-8") as f:
    print(json.dumps(json.load(f), indent=2, ensure_ascii=False))