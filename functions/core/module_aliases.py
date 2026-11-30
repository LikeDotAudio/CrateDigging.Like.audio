"""B-04: make bare-name imports (import library_view) resolve to the package module
(functions.library.library_view) so each module loads once with one copy of its state.

config.py still puts the functions/* folders on sys.path and the project root still has symlinks into
functions/; until those go, install() keeps both import spellings pointing at the same module object.
"""
import importlib
import os
import sys

_FUNCTIONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PROJECT_ROOT = os.path.dirname(_FUNCTIONS)


def _root_symlinked_modules():
    """{bare_name: 'functions.pkg.mod'} for every root *.py symlink that points into functions/."""
    out = {}
    try:
        names = os.listdir(_PROJECT_ROOT)
    except OSError:
        return out
    for n in names:
        p = os.path.join(_PROJECT_ROOT, n)
        if not (n.endswith(".py") and os.path.islink(p)):
            continue
        real = os.path.realpath(p)
        try:
            rel = os.path.relpath(real, _FUNCTIONS)
        except ValueError:
            continue
        if rel.startswith("..") or not os.path.exists(real):
            continue
        out[n[:-3]] = "functions." + rel[:-3].replace(os.sep, ".")
    return out


class _AliasFinder:
    """Meta-path finder: `import bare` loads `functions.x.bare` and binds both names to it."""

    def __init__(self, mapping):
        self.mapping = mapping

    def find_spec(self, name, path=None, target=None):
        full = self.mapping.get(name)
        if not full:
            return None
        import importlib.util
        return importlib.util.spec_from_loader(name, _AliasLoader(full))


class _AliasLoader:
    def __init__(self, full):
        self.full = full

    def create_module(self, spec):
        return importlib.import_module(self.full)

    def exec_module(self, module):
        pass


def install():
    mapping = _root_symlinked_modules()
    # modules already imported under the bare name: point the package name at the same object
    for bare, full in mapping.items():
        if bare in sys.modules and full not in sys.modules:
            sys.modules[full] = sys.modules[bare]
        elif full in sys.modules:
            sys.modules[bare] = sys.modules[full]
    if not any(isinstance(f, _AliasFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _AliasFinder(mapping))
    return mapping
