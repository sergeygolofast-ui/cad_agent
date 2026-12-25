.PHONY: verify clean

verify:
	$(PYTHON) scripts/verify_all.py

clean:
	rm -rf out
