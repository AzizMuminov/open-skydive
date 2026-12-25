"""Stands in for numba in the Mac app. mlx_whisper imports it for the times of single words, which Open Skydive never asks
for, and the real one is 150 MB."""


def jit(*args, **options):
    return lambda f: f
