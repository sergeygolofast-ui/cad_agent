ifneq ($(wildcard .venv/bin/python),)
PYTHON ?= .venv/bin/python
else
PYTHON ?= python3
endif

.PHONY: verify clean

verify:
	$(PYTHON) scripts/verify_all.py

	.venv/bin/python -m unittest -v tests/test_door_cli_validation.py
clean:
	rm -rf out

.PHONY: verify-placement
verify-placement:
	python3 scripts/verify_placement_diff.py
