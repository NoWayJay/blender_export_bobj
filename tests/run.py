"""Run every test inside Blender:

blender --background --factory-startup --python-exit-code 1 --python tests/run.py
"""

import importlib.util
import os
import sys
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS)
sys.dont_write_bytecode = True


def load_addon():
    root = os.path.dirname(TESTS)
    spec = importlib.util.spec_from_file_location(
        'io_export_bobj', os.path.join(root, '__init__.py'), submodule_search_locations=[root])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.register()


load_addon()
suite = unittest.defaultTestLoader.discover(TESTS)
result = unittest.TextTestRunner(verbosity=2).run(suite)

if not result.wasSuccessful() or not result.testsRun:
    raise SystemExit('Tests failed')
