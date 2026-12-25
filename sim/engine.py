"""C 엔진(core/)을 파이썬에서 부른다. 확률은 여기서 정수로 바꿔 넘긴다."""
import ctypes as ct
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
AGES, SEXES = 101, 2
EXTRA = 6  # 지역별로 세는 것: Year의 pop 다음 항목들
subprocess.run(["make", "-s", "sim/_core.so"], cwd=ROOT, check=True)
_lib = ct.CDLL(str(ROOT / "sim/_core.so"))
_P = ct.c_void_p
_lib.w_new.restype = _P
_lib.w_new.argtypes = [_P, ct.c_uint32, ct.c_uint32, ct.c_uint32, ct.c_int, ct.c_double]
_lib.w_step.argtypes = [_P] * 5
_lib.w_free.argtypes = _lib.w_hash.argtypes = _lib.w_count.argtypes = [_P]
_lib.w_diff.argtypes = [_P, _P]
_lib.w_hash.restype = _lib.w_count.restype = ct.c_uint64


def set_threads(n):
    _lib.w_threads(n)


def to_u32(p):
    return np.minimum(np.round(np.clip(p, 0, 1) * 2.0**32), 2.0**32 - 1).astype(np.uint32)


def alias_tables(prob):
    """[..., K] 확률을 별칭표로 바꾼다. 갈 곳을 고르는 데 드는 시간이 지역 수와 무관해진다."""
    k = prob.shape[-1]
    flat = prob.reshape(-1, k)
    cut = np.ones_like(flat)
    other = np.tile(np.arange(k, dtype=np.uint32), (len(flat), 1))
    for row in range(len(flat)):
        q = flat[row] / flat[row].sum() * k
        small, large = [i for i in range(k) if q[i] < 1], [i for i in range(k) if q[i] >= 1]
        while small and large:
            s, g = small.pop(), large[-1]
            cut[row, s], other[row, s] = q[s], g
            q[g] -= 1 - q[s]
            if q[g] < 1:
                small.append(large.pop())
    return to_u32(cut).reshape(prob.shape), other.reshape(prob.shape)


@dataclass
class Rates:
    """die(사망), gone(말소), arrive(새로 등록), move, birth: [지역, 성, 전년 말 나이].

    dest: [이사 묶음, 출발, 도착] (행의 합 1). 묶음 번호는 성*101+나이로 찾는 표로 따로 준다.
    """
    die: np.ndarray
    gone: np.ndarray
    arrive: np.ndarray
    move: np.ndarray
    birth: np.ndarray
    dest: np.ndarray

    def packed(self):
        if not hasattr(self, "_t"):
            arrays = [np.ascontiguousarray(to_u32(x)) for x in (self.die, self.die + (1 - self.die) * self.gone, self.arrive, self.move, self.birth)]
            arrays += [np.ascontiguousarray(x) for x in alias_tables(self.dest)]
            self._t = arrays
            self._ptr = (_P * 7)(*[x.ctypes.data for x in arrays])
        return self._ptr


@dataclass
class Year:
    pop: np.ndarray  # [지역, 성, 나이] 연말 인구
    born: np.ndarray
    dead: np.ndarray
    moved_in: np.ndarray
    moved_out: np.ndarray
    arrived: np.ndarray
    gone: np.ndarray


class World:
    def __init__(self, pop, year, group_table, seed=1, paired=False, grow=0.5):
        self.R = pop.shape[0]
        self.groups = np.ascontiguousarray(group_table, dtype=np.uint8)
        self.paired = paired
        cum = np.cumsum(pop.reshape(-1).astype(np.uint64))
        self._w = _lib.w_new(cum.ctypes.data, self.R, year, seed, paired, grow)

    def step(self, a, b=None):
        cells = self.R * SEXES * AGES
        size = cells + EXTRA * self.R
        out = np.zeros(size * (2 if self.paired else 1), np.uint32)
        if _lib.w_step(self._w, self.groups.ctypes.data, a.packed(), b.packed() if self.paired else None, out.ctypes.data):
            raise MemoryError("신생아 자리가 모자란다. grow를 키운다.")
        res = [Year(o[:cells].reshape(self.R, SEXES, AGES), *o[cells:].reshape(EXTRA, self.R))
               for o in out.reshape(-1, size)]
        return res if self.paired else res[0]

    def diff(self):
        out = np.zeros(4, np.uint32)
        _lib.w_diff(self._w, out.ctypes.data)
        return dict(zip(("other_region", "only_a", "only_b", "alive_differs"), map(int, out)))

    def fingerprint(self):
        return _lib.w_hash(self._w)

    def ever(self):
        return _lib.w_count(self._w)

    def __del__(self):
        if getattr(self, "_w", None):
            _lib.w_free(self._w)
