"""SubGlass: live translated subtitles for Windows system audio."""

import os

__version__ = "0.4.4"

# Native libraries read these once, when they load. Measured on an 8-core laptop, Whisper small.en
# plus NLLB: 4.8 GB of committed memory -> 1.5 GB, and recognition got 17% faster.
# oneDNN, which multiplies the matrices for CTranslate2, keeps prepared code for every length of
# phrase it has seen. No two phrases are alike, so in 8 minutes of a talk 0.7 GB became 1.5 GB.
os.environ.setdefault("ONEDNN_PRIMITIVE_CACHE_CAPACITY", "0")  # no slower without it
os.environ.setdefault("CT2_PACKED_GEMM", "0")  # a packed copy reserves 4 bytes per INT8 weight
os.environ.setdefault("CT2_CPU_ALLOCATOR_CACHE_MB", "64")  # reuse buffers between segments
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # NumPy reserves ~30 MB for every thread
