"""Stands in for huggingface_hub in the Mac app: the speech model is inside, so nothing is downloaded."""


def snapshot_download(*args, **options):
    raise OSError("The app has its speech model inside and downloads none.")
