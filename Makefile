ifneq ($(wildcard $(PYTHON)),)
PYTHON ?= $(PYTHON)
else
PYTHON ?= python3
endif

.PHONY: verify clean

verify:
	$(PYTHON) scripts/verify_all.py

	$(PYTHON) -m unittest -v tests/test_door_cli_validation.py
clean:
	rm -rf out

.PHONY: verify-placement
verify-placement:
	python3 scripts/verify_placement_diff.py
