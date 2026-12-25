"""C 엔진(core/)을 파이썬에서 부른다."""
import ctypes as ct
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
AGES, SEXES = 101, 2
CELLS = SEXES * AGES
EXTRA = 7  # 지역별로 세는 것: Year의 pop 다음 항목들
subprocess.run(["make", "-s", "sim/_core.so"], cwd=ROOT, check=True)
_lib = ct.CDLL(str(ROOT / "sim/_core.so"))
_P = ct.c_void_p
_lib.w_new.restype = _P
_lib.w_new.argtypes = [_P, ct.c_uint32, ct.c_uint32, ct.c_uint32, ct.c_int, ct.c_double, _P]
_lib.w_copy.restype = _P
_lib.w_copy.argtypes = [_P]
_lib.w_step.argtypes = [_P] * 5 + [ct.c_int]
_lib.w_free.argtypes = _lib.w_hash.argtypes = _lib.w_count.argtypes = [_P]
_lib.w_diff.argtypes = _lib.w_elders.argtypes = [_P, _P]
_lib.w_partnered.argtypes = [_P, ct.c_uint32, _P]
_lib.w_tables.argtypes = [_P, _P, ct.c_uint32, _P]
_lib.w_peek.argtypes = _lib.w_kin.argtypes = [_P, ct.c_uint32, ct.c_uint32, ct.c_uint32]
_lib.w_size.argtypes = [_P, ct.c_uint32]
_lib.w_peek.restype = _lib.w_size.restype = _lib.w_kin.restype = ct.c_uint32
_lib.w_hash.restype = _lib.w_count.restype = ct.c_uint64


def set_threads(n):
    _lib.w_threads(n)


class _Model(ct.Structure):
    _fields_ = [("regions", ct.c_uint32), ("groups", ct.c_uint32), ("years", ct.c_uint32)] + [
        (n, _P) for n in ("die", "gone", "arrive", "birth_level", "birth_curve", "flow", "people", "pull", "level", "band", "group")]


class _Rule(ct.Structure):
    _fields_ = [("group", _P), ("start", _P), ("to", _P), ("factor", ct.c_double)]


class _Policy(ct.Structure):
    _fields_ = [("birth", _P), ("rules", ct.c_uint32), ("rule", _P)]


@dataclass
class Policy:
    """birth: 지역별 출산율 배율. rules: (이사 묶음 표시, 출발 표시, 도착 표시, 배율) 목록."""
    birth: np.ndarray
    rules: list


TYPES = dict(die=np.float32, gone=np.float32, arrive=np.float32, birth_level=np.float32, birth_curve=np.float32,
             flow=np.uint32, people=np.float32, pull=np.float32, level=np.float32, band=np.uint8, group=np.uint8)


class Model:
    """맞춘 모형. 항목의 모양은 core/sim.h의 Model과 같다. 화면에도 이 배열을 그대로 싣는다."""

    def __init__(self, **arrays):
        for name, kind in TYPES.items():
            setattr(self, name, np.ascontiguousarray(arrays[name], dtype=kind))
        self.Y, self.R = self.birth_level.shape
        self.G = len(self.band)

    def rates(self, policy=None, year=0):
        """expected.py가 쓰는 실수 확률. 엔진용 정수 표와 따로 계산해 서로를 확인한다."""
        R, y = self.R, min(year, self.Y - 1)
        v = self.pull[y].astype(float)
        f = self.flow.astype(float)[self.band] * v[:, None, :] * (self.level[y][:, None] / (v * self.people))[:, :, None]
        birth = np.zeros((R, SEXES, AGES))
        birth[:, 1] = self.birth_level[y].astype(float)[:, None] * self.birth_curve.astype(float)
        if policy:
            birth *= np.asarray(policy.birth, float)[:, None, None]
            for g, o, d, x in policy.rules:
                f = f * np.where(np.einsum("g,o,d->god", g > 0, o > 0, d > 0), x, 1)
        out = f.sum(-1)
        move = np.minimum(out, 0.9).T[:, self.group].reshape(R, SEXES, AGES)
        dest = np.where(out[..., None] > 0, f / np.maximum(out, 1e-300)[..., None], 1 / R)
        spread = lambda x: np.broadcast_to(x.reshape(SEXES, AGES).astype(float), birth.shape)
        return Exact(self.die.reshape(birth.shape).astype(float), spread(self.gone[y]), spread(self.arrive[y]), move, birth, dest, self.group)

    def tables(self, policy=None, year=0):
        """첫해(year=0)부터 센 해의 표."""
        R, G = self.R, self.G
        out = [np.zeros((R, CELLS), np.uint32) for _ in range(5)] 
        out += [np.zeros((G, R, R), np.uint32) for _ in range(2)] + [np.zeros((R, CELLS), np.uint32)]
        out += [np.zeros((G, R, R), np.uint32) for _ in range(2)]
        m = _Model(R, G, self.Y, *[getattr(self, n).ctypes.data for n in TYPES])
        p, keep = None, []
        if policy:
            rules = (_Rule * max(1, len(policy.rules)))()
            for i, (g, o, d, x) in enumerate(policy.rules):
                arr = [np.ascontiguousarray(v, dtype=np.uint8) for v in (g, o, d)]
                keep += arr
                rules[i] = _Rule(*[v.ctypes.data for v in arr], float(x))
            birth = np.ascontiguousarray(policy.birth, dtype=np.float32)
            keep += [birth, rules]
            p = _Policy(birth.ctypes.data, len(policy.rules), ct.cast(rules, _P))
            keep.append(p)
        _lib.w_tables(ct.byref(m), ct.byref(p) if p else None, year, (_P * 10)(*[x.ctypes.data for x in out]))
        return Tables(out, p, keep)


FAMILY = dict(couple=np.float32, gap=np.float32, mother=np.float32, marry=np.float32)


class Family:
    """처음 가족을 잇는 확률. 항목의 모양은 core/sim.h의 Family와 같다."""

    def __init__(self, **arrays):
        for name, kind in FAMILY.items():
            setattr(self, name, np.ascontiguousarray(arrays[name], dtype=kind))
        self.c = (_P * len(FAMILY))(*[getattr(self, n).ctypes.data for n in FAMILY])


@dataclass
class Exact:
    die: np.ndarray
    gone: np.ndarray
    arrive: np.ndarray
    move: np.ndarray
    birth: np.ndarray
    dest: np.ndarray
    group: np.ndarray


class Tables:
    def __init__(self, arrays, policy, keep):
        self.arrays, self.keep = arrays, keep
        self.ptr = (_P * 11)(*[x.ctypes.data for x in arrays], ct.addressof(policy) if policy else None)


@dataclass
class Year:
    pop: np.ndarray  # [지역, 성, 나이] 연말 인구
    born: np.ndarray
    dead: np.ndarray
    moved_in: np.ndarray
    moved_out: np.ndarray
    arrived: np.ndarray
    gone: np.ndarray
    alone: np.ndarray  # 배우자와 함께 살지 않는 65세 이상
    lead: np.ndarray = None  # [지역, 성, 전년 말 나이] 이사를 스스로 정한 사람
    went: np.ndarray = None  # [지역, 성, 전년 말 나이] 이사한 사람


class World:
    def __init__(self, pop, year, group_table, seed=1, paired=False, grow=0.5, family=None):
        self.R = pop.shape[0]
        self.groups = np.ascontiguousarray(group_table, dtype=np.uint8)
        self.paired = paired
        self.cum = cum = np.cumsum(pop.reshape(-1).astype(np.uint64))
        self.start = year
        self._w = _lib.w_new(cum.ctypes.data, self.R, year, seed, paired, grow, family.c if family else None)
        self.family = family

    def copy(self):
        w = object.__new__(World)
        w.__dict__.update(self.__dict__)
        w._w = _lib.w_copy(self._w)
        return w

    def step(self, a, b=None, who=False):
        cells = self.R * SEXES * AGES
        size = cells + EXTRA * self.R + (2 * cells if who else 0)
        out = np.zeros(size * (2 if self.paired else 1), np.uint32)
        if _lib.w_step(self._w, self.groups.ctypes.data, a.ptr, b.ptr if self.paired else None, out.ctypes.data, int(who)):
            raise MemoryError("신생아 자리가 모자란다. grow를 키운다.")
        end, cube = cells + EXTRA * self.R, (self.R, SEXES, AGES)
        res = [Year(o[:cells].reshape(cube), *o[cells:end].reshape(EXTRA, self.R), *(x.reshape(cube) for x in np.split(o[end:], 2) if who))
               for o in out.reshape(-1, size)]
        return res if self.paired else res[0]

    def diff(self):
        out = np.zeros(4, np.uint32)
        _lib.w_diff(self._w, out.ctypes.data)
        return dict(zip(("other_region", "only_a", "only_b", "alive_differs"), map(int, out)))

    def fingerprint(self):
        return _lib.w_hash(self._w)

    def size(self, chunk):
        return _lib.w_size(self._w, chunk)

    def peek(self, chunk, i, other=False):
        return _lib.w_peek(self._w, chunk, i, int(other))

    def kin(self, chunk, i, mate=False):
        """엄마나 배우자의 칸 번호. 없으면 -1."""
        return _lib.w_kin(self._w, chunk, i, int(mate)) - 1

    def partnered(self, year):
        """여성의 나이별 [배우자가 있는 사람, 전체]."""
        out = np.zeros((2, AGES), np.uint64)
        _lib.w_partnered(self._w, year, out.ctypes.data)
        return out.astype(float)

    def elders(self):
        """지역별로 배우자와 함께 살지 않는 65세 이상."""
        out = np.zeros(self.R, np.uint32)
        _lib.w_elders(self._w, out.ctypes.data)
        return out

    def ever(self):
        return _lib.w_count(self._w)

    def __del__(self):
        if getattr(self, "_w", None):
            _lib.w_free(self._w)
