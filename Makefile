SRC = core/sim.c core/tables.c
sim/_core.so: $(SRC) core/native.c core/sim.h
	cc -O3 -march=native -ffp-contract=off -fopenmp -shared -fPIC -Wall -Wextra $(SRC) core/native.c -o $@

web/core.wasm: $(SRC) core/web.c core/sim.h
	clang --target=wasm32 -O3 -ffp-contract=off -mbulk-memory -ffreestanding -nostdlib -Wall -Wextra -Wl,--no-entry -Wl,-z,stack-size=65536 $(SRC) core/web.c -o $@
