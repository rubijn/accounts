"""Google: for now only the key of a service account, kept in its file and read there by the
project. Declared without a check and without a variable: user consent, refresh and the check are
still to build."""
from . import base

SERVICE = base.Service(
    name="google",
    secrets=("credentials",),
    env={},
)
