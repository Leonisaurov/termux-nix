# Receta reproducible de Meson (Python puro) desde sdist fijado de PyPI.
# Meson no está empaquetado en termux-main APT; esta receta usa
# termuxpkgs.buildPythonApplication y el python del catálogo. La URL y el
# sha256 están versionados: no hay descarga abierta ni resolución de versión.
{ buildPythonApplication, fetchurl }:
buildPythonApplication {
  pname = "meson";
  version = "1.12.1";
  src = fetchurl {
    url = "https://files.pythonhosted.org/packages/f9/c9/8c9983f4f3d9c4e22fd76bcf8cd053e4472aefae45fd044669b6daa34b53/meson-1.12.1.tar.gz";
    sha256 = "ab0a6ca09f8ef70c564c8241fb5a23957886a0b53fb58412b5e07eaf07dba743";
    name = "meson-1.12.1.tar.gz";
  };
  entryPoint = "meson.py";
  mainProgram = "meson";
  meta = {
    description = "Meson build system (receta termuxpkgs desde sdist PyPI fijado)";
    homepage = "https://mesonbuild.com";
    license = "Apache-2.0";
    mainProgram = "meson";
  };
}
