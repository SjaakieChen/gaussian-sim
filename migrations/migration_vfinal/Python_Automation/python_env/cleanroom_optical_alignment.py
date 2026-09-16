"""Compatibility entry; implementation lives in cleanroom.programs.optical_alignment."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("cleanroom.programs.optical_alignment", run_name="__main__")
else:
    import sys
    from cleanroom.programs import optical_alignment as _implementation

    # Preserve readers that execute a module spec directly, as well as normal
    # imports. Normal imports share the implementation's global namespace, so
    # existing test/application replacement of callbacks remains effective.
    globals().update({key: value for key, value in vars(_implementation).items()
                      if key not in {"__name__", "__file__", "__package__", "__spec__",
                                     "__loader__", "__cached__", "__builtins__"}})
    sys.modules[__name__] = _implementation
