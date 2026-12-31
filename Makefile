PYTHON ?= python3
export PLATFORMIO_CORE_DIR := $(CURDIR)/.build/pio

.PHONY: verify test formal firmware
verify: test firmware
	$(PYTHON) -m unittest discover -s tests -p checked_output.py
	$(PYTHON) verify.py

formal:
	sh formal/verify.sh

test:
	$(PYTHON) -m unittest discover -s tests

firmware:
	$(PYTHON) rattle_s3.py --checked examples/max.rt -o harness/max.S
	$(PYTHON) rattle_s3.py --checked tests/mask.rt -o harness/mask.S
	$(PYTHON) -m platformio run -j 2
