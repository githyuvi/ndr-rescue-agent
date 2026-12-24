"""Everything that depends on the model, one folder per feature (LLD 06 §3.6, DEV-031, SD-49).

Each folder has an interface in ``base.py`` and its implementations. ``registry.py`` says which
implementation each model uses. A model that is not registered cannot be run.
"""
