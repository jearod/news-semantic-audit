PYTHON := .venv/bin/python
N ?= 10

.PHONY: explore corpus-base alter-dry-run alter-corpus audit-corpus

explore:
	$(PYTHON) -m src.data.01_explore_ccnews --sample-size 25000

corpus-base:
	$(PYTHON) -m src.data.02_build_base_corpus

alter-dry-run:
	$(PYTHON) -m src.data.03_generate_alterations --dry-run --dry-run-n $(N)

alter-corpus:
	$(PYTHON) -m src.data.03_generate_alterations

audit-corpus:
	$(PYTHON) -m src.data.audit_corpus

survey-sample:
	$(PYTHON) -m src.data.04_build_survey_sample