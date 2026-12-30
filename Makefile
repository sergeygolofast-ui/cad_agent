ifeq ($(origin PYTHON),undefined)
ifneq ($(wildcard .venv/bin/python),)
PYTHON := .venv/bin/python
else
PYTHON := python3
endif
endif

.PHONY: verify clean

verify:
	$(PYTHON) scripts/verify_all.py

	$(PYTHON) -m unittest -v tests/test_door_cli_validation.py tests/test_dxf_solver.py tests/test_dxf_repair_loop.py
clean:
	rm -rf out

.PHONY: verify-placement
PLACEMENT_MAX_SHIFT ?= 
PLACEMENT_MAX_DROPPED ?= 
PLACEMENT_DIFF_ARGS = $(if $(PLACEMENT_MAX_SHIFT),--max-shift $(PLACEMENT_MAX_SHIFT),) $(if $(PLACEMENT_MAX_DROPPED),--max-dropped $(PLACEMENT_MAX_DROPPED),)

verify-placement:
	$(PYTHON) scripts/verify_placement_diff.py $(PLACEMENT_DIFF_ARGS)
