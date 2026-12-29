# Auditoría Semántica de Noticias Digitales (`news-semantic-audit`)

Repositorio reproducible para la construcción y alteración controlada de un corpus balanceado (50/50) de noticias digitales colombianas publicadas en 2021, orientado a la evaluación explicable de calidad periodística y manipulación semántica en español.

## Descripción general

El flujo implementado cubre actualmente la **Fase 1 (corpus base legítimo)** y la **Fase 2 (alteración multifactorial controlada)**:

- **Corpus base:** 721 artículos legítimos de 2021 procedentes de 8 medios colombianos (`pulzo.com`, `elpais.com.co`, `vanguardia.com`, `eluniversal.com.co`, `confidencialcolombia.com`, `portafolio.co`, `elcolombiano.com` y `semana.com`), con una longitud controlada de **250 a 360 palabras** para eliminar la extensión como variable confusora.
- **Balanceo estratificado 50/50:** división determinística por dominio en **361 noticias legítimas (`label = 0`)** y **360 noticias alteradas sintéticamente (`label = 1`)**.
- **Alteración multifactorial controlada (F1–F8):** cada artículo alterado recibe una combinación balanceada de varios factores simultáneos (registrada en columnas binarias `inj_F1` a `inj_F8`), respetando la exclusión lógica entre autoría híbrida (`F6`) y reescritura sintética total (`F7`):
  - **F1:** Suplantación de dominio/emisor dudoso y eliminación de metadatos de autoría *(programático)*.
  - **F2:** Eliminación de fuentes verificables/citas textuales e introducción de sesgo *(LLM)*.
  - **F3:** Incongruencia editorial titular–cuerpo o *clickbait* contradictorio *(LLM)*.
  - **F4:** Carga emocional y polarización dirigida hacia entidades *(LLM)*.
  - **F5:** Distorsión estilométrica y deterioro de la legibilidad *(LLM)*.
  - **F6:** Autoría híbrida encubierta en un único párrafo interno + edición post-publicación en `date_modify` *(LLM + programático)*.
  - **F7:** Reescritura sintética completa del cuerpo *(LLM)*.
  - **F8:** Amenazas textuales/adversarias: homoglifos Unicode, *prompt injection* o sufijo *spam* *(programático)*.
- **Trazabilidad:** todas las semillas (`seed = 42`), plantillas de *prompts* y parámetros del modelo están versionados en `configs/`, y cada artefacto `.parquet` genera automáticamente un manifiesto **SHA-256** en `data/manifests/`.

---

## Estructura del repositorio

```text
news-semantic-audit/
├── configs/
│   ├── config.yaml                  # Parámetros globales, rangos del corpus y configuración de Ollama
│   ├── domains_whitelist.txt        # Lista blanca de dominios periodísticos colombianos
│   └── alteration_prompts.yaml      # Prompts modulares (F2–F7) y payloads programáticos (F1, F8)
├── data/
│   ├── interim/                     # Artefactos intermedios y corpus (.parquet, .jsonl, .md) [ignorado en Git]
│   └── manifests/                   # Manifiestos SHA-256 y metadatos estadísticos [versionado en Git]
├── notebooks/
│   └── ollama_colab_gpu.ipynb       # Utilidad opcional para levantar Ollama en GPU T4 de Google Colab
├── src/
│   ├── data/
│   │   ├── 01_explore_ccnews.py     # Exploración de muestra en CC-News (español 2021)
│   │   ├── 02_build_base_corpus.py  # Filtrado, limpieza y congelación del corpus legítimo base
│   │   └── 03_generate_alterations.py # Generación multifactorial controlada con validadores y checkpointing
│   └── utils/
│       ├── config.py                # Carga de configuración y fijación de semillas
│       └── hashing.py               # Generación de manifiestos SHA-256
├── .env                             # Variables locales sensibles o temporales [ignorado en Git]
├── Makefile                         # Atajos reproducibles para cada etapa del pipeline
├── requirements.txt                 # Dependencias exactas de Python
└── README.md
```

> **Política de Git:** los archivos de texto y datasets binarios en `data/interim/` y el archivo `.env` están excluidos en `.gitignore`. En el repositorio se versionan únicamente código, configuraciones y los manifiestos de integridad en `data/manifests/`.

---

## Requisitos previos e instalación local

- **Python:** 3.10 o superior (probado en Ubuntu / WSL2).
- **Herramientas opcionales:** `make` (`sudo apt update && sudo apt install -y make`). Todos los comandos pueden ejecutarse indistintamente con `make` o invocando `.venv/bin/python` directamente.
- **Ollama:** instalado en local o expuesto de forma remota (ver sección de ejecución con Ollama).

```bash
# 1. Clonar el repositorio
git clone <URL_DEL_REPOSITORIO>
cd news-semantic-audit

# 2. Crear y activar el entorno virtual
python3 -m venv .venv
source .venv/bin/activate

# 3. Instalar dependencias
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Variables de entorno y configuración

### 1. Archivo `.env` (raíz del proyecto)

Crea un **archivo de texto plano** (no una carpeta) llamado `.env` en la raíz del repositorio:

| Variable | Obligatoria | Descripción | Ejemplo |
| :--- | :---: | :--- | :--- |
| `OLLAMA_HOST` | No | URL del servidor Ollama. Si se omite, usa `alteration.ollama_host` de `configs/config.yaml` (`http://localhost:11434`). Útil para conectar WSL con Windows o apuntar al túnel de Google Colab. | `http://localhost:11434` o `https://xxxx.trycloudflare.com` |
| `HF_TOKEN` | No | Token de lectura de Hugging Face (recomendado si la descarga en *streaming* de CC-News presenta límites de tasa). | `hf_xxxxxxxxxxxxxxxxx` |

### 2. Parámetros clave en `configs/config.yaml`

| Bloque | Clave | Valor por defecto | Función |
| :--- | :--- | :---: | :--- |
| `project` | `seed` | `42` | Semilla global para partición estratificada, asignación de factores y llamadas a Ollama. |
| `corpus` | `year_min` / `year_max` | `2021` / `2021` | Ventana temporal de filtrado en CC-News. |
| `corpus` | `min_words` / `max_words` | `250` / `360` | Rango estricto de palabras tanto para el corpus base como para las salidas alteradas. |
| `corpus` | `max_per_domain` | `150` | Tope máximo de artículos por medio periodístico. |
| `corpus` | `alteration_ratio` | `0.50` | Proporción de noticias destinadas a alteración controlada (50/50 estratificado). |
| `alteration` | `model` | `qwen2.5:7b` | Modelo servido por Ollama para generar las transformaciones textuales (F2–F7). |
| `alteration` | `temperature` / `top_p` | `0.4` / `0.9` | Control de variabilidad controlada en la generación. |
| `alteration` | `min_factors_per_article` / `max_factors_per_article` | `2`–`4` (o `3`–`4`) | Cantidad de factores simultáneos inyectados por artículo alterado. |
| `alteration` | `max_retries` | `5` | Reintentos automáticos con retroalimentación correctiva cuando falla una regla de validación. |

---

## Fuente y carga de datos (CC-News Multilingual)

El corpus base proviene del conjunto público **[`CloverSearch/cc-news-mutlilingual`](https://huggingface.co/datasets/CloverSearch/cc-news-mutlilingual)** alojado en Hugging Face *(nota: el identificador conserva el error tipográfico original `mutlilingual` del repositorio fuente)*.

### Cómo se cargan los datos (sin descarga manual)

El repositorio completo supera los 500 GB (noticias de 2016 a 2021 en decenas de idiomas). Por esta razón, **no es necesario clonar ni descargar el dataset manualmente**:

1. **Lectura en *streaming*:** los scripts `src/data/01_explore_ccnews.py` y `src/data/02_build_base_corpus.py` se conectan directamente a Hugging Face y leen al vuelo únicamente los fragmentos de español de 2021 (`2021/es00.jsonl.gz` a `2021/es03.jsonl.gz`), descartando en memoria los artículos que no cumplen los criterios.
2. **Filtrado sobre la marcha:** durante el *streaming* se aplican los filtros definidos en `configs/config.yaml` y `configs/domains_whitelist.txt` (dominios colombianos permitidos, año `2021`, rango de `250–360` palabras, tope `max_per_domain: 150` y límite de escaneo `max_scanned: 300000`).
3. **Persistencia local:** el primer archivo que se escribe en disco es `data/interim/corpus_legitimo_base.parquet` al ejecutar `make corpus-base` (Paso 2).

### Autenticación recomendada (`HF_TOKEN`)

El dataset es de acceso público, por lo que puedes ejecutar los scripts sin iniciar sesión. Sin embargo, para evitar cortes por límite de peticiones (`HTTP 429 Too Many Requests`) durante el *streaming* de los archivos `.jsonl.gz`, se recomienda crear un token gratuito de lectura en [Hugging Face Settings → Access Tokens](https://huggingface.co/settings/tokens) y guardarlo en tu archivo `.env`:

```env
HF_TOKEN=hf_tu_token_de_lectura
```

### Comprobación rápida de acceso antes del Paso 1

Si quieres verificar que tu entorno alcanza el archivo remoto de Hugging Face antes de lanzar `make explore`:

```bash
curl -I -L "[https://huggingface.co/datasets/CloverSearch/cc-news-mutlilingual/resolve/main/2021/es00.jsonl.gz](https://huggingface.co/datasets/CloverSearch/cc-news-mutlilingual/resolve/main/2021/es00.jsonl.gz)" | head -n 5
```

Una respuesta `HTTP/2 200` (o `302` seguido de `200`) confirma que el acceso en *streaming* está disponible.
---

## Configuración del motor LLM (Ollama): Local vs. Google Colab

> > **Nota sobre el entorno de ejecución:** las pruebas y la generación del lote completo de 360 alteraciones de este proyecto se ejecutaron delegando únicamente el servidor **Ollama (`qwen2.5:7b`)** a una **GPU NVIDIA T4 en Google Colab desde VS Code**, mientras los scripts, *checkpoints* y archivos `.parquet` se mantuvieron en local. Con este esquema, la generación completa tardó aproximadamente **6 horas y 30 minutos** (~65 segundos por artículo en promedio, incluyendo los ciclos de reintento automático del validador de longitud/factores y la latencia del túnel HTTP), evitando tiempos de ejecución considerablemente mayores en CPU local. **El uso de Google Colab no es obligatorio**: el *pipeline* funciona exactamente igual 100 % en local si dispones de GPU propia o toleras un mayor tiempo de cómputo en CPU.

### Opción A: Ejecución 100 % local

1. Instala [Ollama](https://ollama.com/) en tu máquina y descarga el modelo configurado:
   ```bash
   ollama pull qwen2.5:7b
   ```
2. Verifica que el servicio esté activo y liste el modelo:
   ```bash
   curl -s http://localhost:11434/api/tags
   ```
3. Asegúrate de no tener una URL remota en `OLLAMA_HOST` dentro de `.env` (o configúralo explícitamente como `OLLAMA_HOST=http://localhost:11434`).

*(Si ejecutas Python en WSL2 y Ollama corre en Windows, valida que `localhost:11434` responda desde WSL; de lo contrario, coloca la IP del host de Windows en `OLLAMA_HOST`).*

### Opción B: Aceleración con GPU T4 de Google Colab desde VS Code (opcional)

Este método evita subir datos a Google Drive y mantiene todo tu flujo local intacto:

1. **Instala las extensiones en VS Code:** instala **Jupyter** y la extensión oficial **Google Colab** (publicada por Google) desde el Marketplace (`Ctrl + Shift + X`).
2. **Conecta un servidor con GPU T4:**
   - Abre `notebooks/ollama_colab_gpu.ipynb`.
   - Haz clic en **Select Kernel** → **Colab** → **New Colab Server** y selecciona acelerador **GPU T4**.
3. **Comprueba que la GPU esté asignada:**
   ```bash
   !nvidia-smi --query-gpu=name,memory.total --format=csv
   ```
   Debe devolver `Tesla T4, 15360 MiB`. Si devuelve `command not found`, elimina el servidor (`Colab: Remove Server`) y crea uno nuevo seleccionando GPU.
4. **Instala Ollama, descarga el modelo y abre el túnel con `cloudflared`:**
   ```python
   import re, subprocess, time

   !sudo apt-get update -qq && sudo apt-get install -y -qq pciutils zstd
   !curl -fsSL [https://ollama.com/install.sh](https://ollama.com/install.sh) | sh
   !wget -q [https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb](https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb)
   !sudo dpkg -i cloudflared-linux-amd64.deb

   subprocess.Popen(["ollama", "serve"], stdout=open("/tmp/ollama.log", "w"), stderr=subprocess.STDOUT)
   time.sleep(5)
   !ollama pull qwen2.5:7b

   # La bandera --http-host-header evita errores 403 de Ollama detrás del túnel
   tunnel = subprocess.Popen(
       ["cloudflared", "tunnel", "--url", "http://localhost:11434", "--http-host-header", "localhost:11434"],
       stdout=subprocess.PIPE,
       stderr=subprocess.STDOUT,
       text=True,
   )

   for line in tunnel.stdout:
       match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
       if match:
           print(f"OLLAMA_HOST={match.group(0)}")
           break
   ```
5. **Configura la URL temporal en local y verifica conectividad:**
   - Pega la línea `OLLAMA_HOST=https://....trycloudflare.com` en tu archivo `.env` local.
   - Desde la terminal de VS Code, comprueba que el modelo responde:
     ```bash
     curl -s "$(grep OLLAMA_HOST .env | cut -d= -f2)/api/tags"
     ```
   - *(El script `03_generate_alterations.py` utiliza `"stream": True` para evitar cortes por inactividad `HTTP 524` de Cloudflare durante la generación).*
6. **Al finalizar:** elimina el servidor desde VS Code (`Colab: Remove Server`) para liberar la cuota gratuita de GPU y borra o comenta `OLLAMA_HOST` en `.env`.

---

## Ejecución paso a paso y lista de comprobación

Ejecuta las etapas en orden y verifica los criterios de control antes de avanzar al siguiente paso.

### Paso 1: Exploración inicial de CC-News

Inspecciona una muestra del *dataset* de noticias en español para confirmar disponibilidad de dominios colombianos y estructura de columnas.

```bash
make explore
# Equivalente sin make:
# .venv/bin/python -m src.data.01_explore_ccnews --sample-size 25000
```

**Cómo comprobar que está bien:**
- El script finaliza sin errores de red ni de autenticación.
- En la salida de consola aparecen dominios incluidos en `configs/domains_whitelist.txt` con fechas válidas de 2021.

---

### Paso 2: Construcción del corpus base legítimo (Fase 1)

Filtra las noticias legítimas según `configs/config.yaml` (año 2021, 250–360 palabras, tope por dominio) y congela el archivo base con su manifiesto SHA-256.

```bash
make corpus-base
# Equivalente sin make:
# .venv/bin/python -m src.data.02_build_base_corpus
```

**Cómo comprobar que está bien antes de continuar:**
1. Verifica que existan los dos artefactos esperados:
   - `data/interim/corpus_legitimo_base.parquet`
   - `data/manifests/corpus_legitimo_base.manifest.json`
2. Confirma el tamaño y el rango de palabras:
   ```bash
   .venv/bin/python -c "
   import pandas as pd
   df = pd.read_parquet('data/interim/corpus_legitimo_base.parquet')
   print('Total:', len(df), '| Dominios:', df['domain'].nunique())
   print('Palabras min/max:', df['word_count'].min(), df['word_count'].max())
   print(df['domain'].value_counts())
   "
   ```
   Deben figurar **721 artículos** distribuidos en **8 dominios**, todos entre **250 y 360 palabras** y sin títulos ni cuerpos vacíos.
3. *(Opcional)* Exporta una muestra legible en Markdown para inspección cualitativa en VS Code (`Ctrl + Shift + V`):
   ```bash
   .venv/bin/python -c "
   import pandas as pd
   df = pd.read_parquet('data/interim/corpus_legitimo_base.parquet')
   sample = df.groupby('domain', group_keys=False).head(2)
   with open('data/interim/muestra_lectura.md', 'w', encoding='utf-8') as f:
       for _, r in sample.iterrows():
           f.write(f'## [{r.domain}] {r.title}\n\n{r.body}\n\n---\n\n')
   "
   ```

---

### Paso 3: Prueba piloto de alteraciones (`dry-run`)

Antes de procesar las 360 noticias, valida la conectividad con Ollama, los tiempos de inferencia y la fidelidad de los *prompts* sobre 5 artículos multifactoriales.

```bash
make alter-dry-run N=5
# Equivalente sin make:
# .venv/bin/python -m src.data.03_generate_alterations --dry-run --dry-run-n 5
```

**Cómo comprobar que está bien antes de lanzar el lote completo:**
Abre `data/interim/dry_run_alteraciones.md` en VS Code (`Ctrl + Shift + V`) y revisa:
- **Extensión y estructura:** todos los cuerpos alterados tienen `<= 360` palabras, entre **3 y 5 párrafos** reales (sin bloques de un solo párrafo ni secuencias literales `\n`).
- **F2 (fuentes/sesgo):** no quedan citas textuales entre comillas simples o dobles ni atribuciones verificables.
- **F3 (incongruencia):** el titular alterado exagera, distorsiona o contradice claramente el cuerpo (no es un resumen fiel).
- **F6 (autoría híbrida):** en el bloque *Comparativa F6* cambió únicamente el párrafo objetivo conservando una longitud cercana al original y sin repetir muletillas idénticas al inicio.
- **F1 y F8:** los dominios suplantados y las amenazas textuales (homoglifos, *prompt injection* o *spam*) aparecen intactos al final del proceso.

---

### Paso 4: Generación del corpus balanceado 50/50 (Fase 2)

Si realizaste pruebas previas con otro modelo o con *prompts* antiguos, elimina primero el *checkpoint* anterior para evitar mezclar versiones:

```bash
rm -f data/interim/alterations_checkpoint.jsonl
make alter-corpus
# Equivalente sin make:
# .venv/bin/python -m src.data.03_generate_alterations
```

> **Reanudación automática:** cada noticia procesada se guarda inmediatamente en `data/interim/alterations_checkpoint.jsonl`. Si la ejecución se interrumpe (por `Ctrl + C` o desconexión de Colab), volver a ejecutar `make alter-corpus` retoma exactamente desde el último artículo pendiente.

**Cómo comprobar que el corpus final está listo:**
1. Verifica que se hayan generado:
   - `data/interim/corpus_balanceado_50_50.parquet`
   - `data/manifests/corpus_balanceado_50_50.manifest.json`
2. Ejecuta una auditoría rápida de integridad, balance y ausencia de colinealidad extrema:
   ```bash
   .venv/bin/python -c "
   import pandas as pd
   df = pd.read_parquet('data/interim/corpus_balanceado_50_50.parquet')
   print('Total filas:', len(df))
   print('Distribución clases:\n', df['label'].value_counts())
   print('\nPalabras por clase:\n', df.groupby('label')['word_count'].agg(['min', 'mean', 'max']).round(1))
   print('\nPárrafos mínimos en alteradas:', df[df['label'] == 1]['paragraph_count'].min())
   inj = [f'inj_F{i}' for i in range(1, 9)]
   print('\nFrecuencia por factor (en alteradas):\n', df[df['label'] == 1][inj].sum())
   print('\nConflicto F6+F7 simultáneos (debe ser 0):', ((df['inj_F6'] == 1) & (df['inj_F7'] == 1)).sum())
   "
   ```
   Criterios de aceptación:
   - `Total filas: 721` (`label 0`: 361, `label 1`: 360).
   - `word_count` máximo `<= 360` en ambas clases y media comparable entre legítimas y alteradas.
   - `Conflicto F6+F7 simultáneos: 0`.
   - El archivo `data/manifests/corpus_balanceado_50_50.manifest.json` registra el `sha256`, el `ollama_model_digest` exacto y la correlación máxima entre factores.

---

**Cómo comprobar que el corpus final está listo:**

1. Verifica que existan los dos artefactos finales:
   - `data/interim/corpus_balanceado_50_50.parquet`
   - `data/manifests/corpus_balanceado_50_50.manifest.json`

2. Ejecuta la auditoría completa de balance, longitud, párrafos, integridad de factores, comillas residuales en `F2`, estratificación por dominio y manifiesto SHA-256:

   ```bash
   make audit-corpus
   # Equivalente sin make:
   # .venv/bin/python -m src.data.audit_corpus
   ```

**Criterios de aceptación (valores de referencia obtenidos en `v0.2-alteracion-50`):**
- **Balance de clases:** 721 filas (`label 0`: 361, `label 1`: 360).
- **Extensión controlada:** máximo `<= 360` palabras en ambas clases y medias equivalentes (`304.5` vs. `302.5` palabras; medianas `305.0` vs. `304.0`).
- **Estructura de párrafos:** `0` artículos alterados colapsados a un único párrafo.
- **Integridad de factores:** frecuencia equilibrada en `inj_F1..inj_F8` (151–160 apariciones cada uno), `0` conflictos `F6 + F7` simultáneos y correlación máxima entre pares `< 0.30` (`0.2671`).
- **Fidelidad de `F2`:** `>= 90 %` de artículos con `F2` (sin `F6`) libres de comillas o citas residuales (`94.8 %` logrado).
- **Estratificación por dominio:** reparto 50/50 exacto en dominios pares y diferencia máxima de ±1 en dominios impares.
- **Trazabilidad:** `data/manifests/corpus_balanceado_50_50.manifest.json` contiene `sha256`, `ollama_model`, parámetros de generación y estadísticas de verificación.

---

## Hitos y control de versiones

| Tag Git | Alcance | Artefacto trazado (SHA-256) |
| :--- | :--- | :--- |
| `v0.1-corpus-base` | Congelación del corpus legítimo base (721 noticias colombianas 2021). | `data/manifests/corpus_legitimo_base.manifest.json` |
| `v0.2-alteracion-50` | Congelación del corpus balanceado 50/50 con alteración multifactorial controlada (`qwen2.5:7b`). | `data/manifests/corpus_balanceado_50_50.manifest.json` |