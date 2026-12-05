"""Ядро магазину.

Першим ділом — значення, змінені в панелі (docs/ENVIRONMENT.md): вони мають
потрапити в os.environ раніше, ніж будь-який модуль прочитає оточення.
"""
from shop import env_store as _env_store

_env_store.apply_to_environ()
