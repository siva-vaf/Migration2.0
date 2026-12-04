PYTHON ?= python

.PHONY: install run test test-unit test-e2e test-real clean

install:
	$(PYTHON) -m pip install -r requirements.txt

run:
	$(PYTHON) -m uvicorn app.main:app --host 0.0.0.0 --port 8020

test:
	$(PYTHON) -m pytest

test-unit:
	$(PYTHON) -m pytest tests/unit

test-e2e:
	$(PYTHON) -m pytest tests/e2e

test-real:
	$(PYTHON) -m pytest tests/e2e/test_real_gemini.py -s

clean:
	$(PYTHON) -c "import shutil; shutil.rmtree('data', ignore_errors=True)"
