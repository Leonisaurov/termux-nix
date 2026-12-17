# Composición de overlays al estilo nixpkgs, sin depender de nixpkgs.
{ }:
let
  composeExtension = f: g: final: prev:
    let
      fApplied = f final prev;
      prev' = prev // fApplied;
    in fApplied // g final prev';

  composeManyExtensions = extensions:
    builtins.foldl'
      (acc: ext: composeExtension acc ext)
      (final: prev: { })
      extensions;

  applyOverlays = base: extensions:
    let
      composed = composeManyExtensions extensions;
      fix = f: let x = f x; in x;
    in fix (final: base // composed final base);
in {
  inherit composeExtension composeManyExtensions applyOverlays;
}
