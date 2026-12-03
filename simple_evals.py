"""Compatibility entry point for existing Python scripts and checkouts."""

if __name__ == "__main__":
    from runpy import run_module

    run_module("simple_plugins_evals", run_name="__main__")
else:
    from simple_plugins_evals import *  # Re-export the original runner API.
