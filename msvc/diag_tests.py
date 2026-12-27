"""Diagnosis only: the upstream tests with policy.bin read into memory instead of memory-mapped."""
import sys, unittest
import numpy as np
sys.path.insert(0, ".")
from server import policy, locks
class Np:
    def __getattr__(self, k): return getattr(np, k)
    @staticmethod
    def memmap(path, dtype, mode): return np.fromfile(path, dtype=dtype)
policy.np = locks.np = Np()
unittest.main(module="tests.test_app", argv=["x", "-v"])
