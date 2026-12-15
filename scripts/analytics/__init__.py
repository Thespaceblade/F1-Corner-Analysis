"""Driver, tyre and pace analytics built on top of the session data.

Everything reads through :mod:`data_access`, so the storage backend (session
JSON today, Parquet later) can change without touching the analysis code.
"""
