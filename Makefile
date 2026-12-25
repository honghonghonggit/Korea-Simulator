sim/_core.so: core/sim.c core/native.c core/sim.h
	cc -O3 -march=native -fopenmp -shared -fPIC -Wall -Wextra core/sim.c core/native.c -o $@

web/core.wasm: core/sim.c core/web.c core/sim.h
	clang --target=wasm32 -O3 -mbulk-memory -ffreestanding -nostdlib -Wall -Wextra -Wl,--no-entry -Wl,-z,stack-size=65536 core/sim.c core/web.c -o $@
