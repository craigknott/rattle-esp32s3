PYTHON ?= python3
export PLATFORMIO_CORE_DIR := $(CURDIR)/.build/pio

.PHONY: verify test firmware
verify: test firmware
	$(PYTHON) verify.py

test:
	$(PYTHON) -m unittest discover -s tests

firmware:
	$(PYTHON) rattle_s3.py examples/max.rt -o harness/max.S
	$(PYTHON) rattle_s3.py tests/mask.rt -o harness/mask.S
	$(PYTHON) -m platformio run -j 2
