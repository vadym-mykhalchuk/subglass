"""SubGlass: live translated subtitles for Windows system audio."""

import os

__version__ = "0.2.0"

# Native libraries read these once, when they load. Measured on an 8-core laptop, Whisper small.en
# plus NLLB: 4.8 GB of committed memory -> 1.5 GB, and recognition got 17% faster.
os.environ.setdefault("CT2_PACKED_GEMM", "0")  # a packed copy reserves 4 bytes per INT8 weight
os.environ.setdefault("CT2_CPU_ALLOCATOR_CACHE_MB", "64")  # reuse buffers between segments
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # NumPy reserves ~30 MB for every thread
