.PHONY: check
check:
	python3 -m unittest discover -v
	$(MAKE) -C kernel test
	$(MAKE) -C kernel clean
