from mods_base import build_mod

from .hooks import (
    close_storage,
    finish_disk_save,
    generate_save,
    load_data_async,
    load_save,
    open_storage,
    post_load_save,
    prepare_disk_save,
    refresh_vendor,
    validate_definition,
)
from .settings import PROTECT_ITEMS, REFRESH_VENDORS

build_mod(
    hooks=[
        close_storage,
        finish_disk_save,
        generate_save,
        load_data_async,
        load_save,
        open_storage,
        post_load_save,
        prepare_disk_save,
        refresh_vendor,
        validate_definition,
    ],
    options=[PROTECT_ITEMS, REFRESH_VENDORS],
)
