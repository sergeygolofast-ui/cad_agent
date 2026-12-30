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

verify-traces:
	.venv/bin/python -c 'import json, pathlib; [json.loads(pathlib.Path(f"out/repair_trace_{v}.json").read_text(encoding="utf-8")) for v in ("V1", "V2")]; print("[OK] repair_trace_V1.json and repair_trace_V2.json valid")'
	PLACEMENT_MAX_SHIFT= PLACEMENT_MAX_DROPPED= $(MAKE) verify-placement

PYTHON ?= .venv/bin/python
OUT_DIR ?= out
CI_REPORT ?= $(OUT_DIR)/ci_report.json
BASELINE_REPORT ?=
MAX_DROPPED ?= 0
MAX_SHIFT_MM ?= 500

.PHONY: ci-agent
ci-agent:
	$(PYTHON) -m cad_agent.ci_runner \
	--out-dir $(OUT_DIR) \
	--report-out $(CI_REPORT) \
	--max-dropped $(MAX_DROPPED) \
	--max-shift-mm $(MAX_SHIFT_MM) \
	$(if $(BASELINE_REPORT),--baseline $(BASELINE_REPORT),)

# === CAD Agent Workspace Suite (managed) ===
PYTHON ?= .venv/bin/python
OUT_DIR ?= out
BASELINE_FILE ?= tests/fixtures/baseline_placement_report.json
MAX_DROPPED ?= 0
MAX_SHIFT_MM ?= 500

.PHONY: lint-ci
lint-ci:
	$(PYTHON) -m cad_agent.workspace_suite verify-all --out-dir $(OUT_DIR) --baseline $(BASELINE_FILE) --max-dropped $(MAX_DROPPED) --max-shift-mm $(MAX_SHIFT_MM) --skip-tests

.PHONY: release-agent
release-agent:
	$(PYTHON) -m cad_agent.release_agent --out-dir $(OUT_DIR) --report-out $(OUT_DIR)/release_report.json --max-dropped $(MAX_DROPPED) --max-shift-mm $(MAX_SHIFT_MM)

.PHONY: workspace-bundle
workspace-bundle:
	$(PYTHON) -m cad_agent.workspace_suite bundle --out-dir $(OUT_DIR) --bundle-out $(OUT_DIR)/cad_agent_bundle.tar.gz
# === End CAD Agent Workspace Suite ===
