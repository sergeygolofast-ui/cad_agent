ifneq ($(wildcard .venv/bin/python),)
PYTHON ?= .venv/bin/python
else
PYTHON ?= python3
endif

.PHONY: verify clean

verify:
	$(PYTHON) scripts/verify_all.py

clean:
	rm -rf out
