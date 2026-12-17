# Utilidades puras mínimas de termuxpkgs.
#
# Subconjunto deliberadamente pequeño de la API de `lib` de nixpkgs. No se
# importa <nixpkgs> ni se copia su implementación: cada función se apoya solo
# en `builtins` de Nix 2.36. Si una utilidad no está aquí, se puede añadir en
# un overlay propio o pasar por `overrides`.
{ }:
rec {
  # --- combinadores básicos ------------------------------------------------
  id = x: x;
  const = x: _: x;
  flip = f: a: b: f b a;

  # --- listas --------------------------------------------------------------
  concatLists = builtins.concatLists;
  concatMap = builtins.concatMap;
  map = builtins.map;
  filter = builtins.filter;
  foldl' = builtins.foldl';
  length = builtins.length;
  head = builtins.head;
  tail = builtins.tail;
  elem = builtins.elem;
  elemAt = builtins.elemAt;
  listToAttrs = builtins.listToAttrs;
  genList = builtins.genList;
  sort = builtins.sort;
  any = builtins.any;
  all = builtins.all;
  partition = builtins.partition;

  optional = cond: elem: if cond then [ elem ] else [ ];
  optionals = cond: elems: if cond then elems else [ ];

  reverseList = list:
    builtins.foldl' (acc: x: [ x ] ++ acc) [ ] list;

  unique = list:
    let
      go = acc: seen: xs:
        if xs == [ ] then reverseList acc
        else
          let x = builtins.head xs;
              rest = builtins.tail xs;
          in if builtins.elem x seen
             then go acc seen rest
             else go ([ x ] ++ acc) ([ x ] ++ seen) rest;
    in go [ ] [ ] list;

  flatten = x:
    if builtins.isList x
    then builtins.concatMap flatten x
    else [ x ];

  # --- attrsets ------------------------------------------------------------
  mapAttrs = builtins.mapAttrs;
  attrNames = builtins.attrNames;
  attrValues = builtins.attrValues;
  hasAttr = builtins.hasAttr;
  getAttr = builtins.getAttr;
  removeAttrs = builtins.removeAttrs;
  intersectAttrs = builtins.intersectAttrs;
  catAttrs = builtins.catAttrs;

  nameValuePair = name: value: { inherit name value; };

  mapAttrs' = f: set:
    builtins.listToAttrs
      (map (name: f name set.${name}) (builtins.attrNames set));

  filterAttrs = pred: set:
    builtins.listToAttrs
      (builtins.concatMap
        (name:
          let value = set.${name};
          in if pred name value
             then [ { inherit name value; } ]
             else [ ])
        (builtins.attrNames set));

  optionalAttrs = cond: attrs: if cond then attrs else { };

  attrByPath = path: default: set:
    let
      go = xs: cur:
        if xs == [ ] then cur
        else
          let name = builtins.head xs;
              rest = builtins.tail xs;
          in if builtins.isAttrs cur && builtins.hasAttr name cur
             then go rest cur.${name}
             else default;
    in go path set;

  hasAttrByPath = path: set:
    let
      go = xs: cur:
        if xs == [ ] then true
        else
          let name = builtins.head xs;
              rest = builtins.tail xs;
          in builtins.isAttrs cur && builtins.hasAttr name cur
             && go rest cur.${name};
    in go path set;

  getAttrFromPath = path: set:
    let
      go = xs: cur:
        if xs == [ ] then cur
        else
          let name = builtins.head xs;
              rest = builtins.tail xs;
          in if builtins.isAttrs cur && builtins.hasAttr name cur
             then go rest cur.${name}
             else throw ("termuxpkgs.lib: falta el atributo '" + name
                         + "' en la ruta solicitada");
    in go path set;

  # --- cadenas -------------------------------------------------------------
  concatStrings = builtins.concatStringsSep "";
  concatStringsSep = builtins.concatStringsSep;

  concatMapStrings = f: list:
    builtins.concatStringsSep "" (map f list);
  concatMapStringsSep = sep: f: list:
    builtins.concatStringsSep sep (map f list);

  optionalString = cond: s: if cond then s else "";

  stringLength = builtins.stringLength;
  substring = builtins.substring;
  replaceStrings = builtins.replaceStrings;
  match = builtins.match;
  split = builtins.split;
  toString = builtins.toString;

  hasPrefix = prefix: s:
    let plen = builtins.stringLength prefix;
    in builtins.substring 0 plen s == prefix;

  hasSuffix = suffix: s:
    let
      slen = builtins.stringLength s;
      plen = builtins.stringLength suffix;
    in slen >= plen
       && builtins.substring (slen - plen) plen s == suffix;

  removePrefix = prefix: s:
    if hasPrefix prefix s
    then builtins.substring (builtins.stringLength prefix)
           (builtins.stringLength s - builtins.stringLength prefix) s
    else s;

  removeSuffix = suffix: s:
    if hasSuffix suffix s
    then builtins.substring 0
           (builtins.stringLength s - builtins.stringLength suffix) s
    else s;

  hasInfix = infix: content:
    let
      ilen = builtins.stringLength infix;
      clen = builtins.stringLength content;
      go = i:
        if i + ilen > clen then false
        else if builtins.substring i ilen content == infix then true
        else go (i + 1);
    in if ilen == 0 then true else go 0;

  # Versión ASCII básica: separa por '.', '_' y '-'.
  splitVersion = v:
    builtins.filter (x: builtins.isString x && x != "")
      (builtins.split "[._-]" v);

  # --- shell ---------------------------------------------------------------
  # Comilla simple POSIX: ' -> '\''
  escapeShellArg = arg:
    let s = builtins.toString arg;
    in "'" + builtins.replaceStrings [ "'" ] [ "'\\''" ] s + "'";

  escapeShellArgs = args:
    builtins.concatStringsSep " " (map escapeShellArg args);

  # --- paquetes / derivaciones --------------------------------------------
  # Acepta derivaciones de Nix, fachadas del catálogo (`{ outPath; ... }`) y
  # paths. El resultado es siempre la ruta de salida como string.
  getOutPath = p:
    if builtins.isAttrs p
    then
      if builtins.hasAttr "outPath" p then p.outPath
      else throw "termuxpkgs.lib.getOutPath: attrset sin outPath"
    else if builtins.isPath p then builtins.toString p
    else builtins.toString p;

  getBin = p: "${getOutPath p}/bin";

  makeBinPath = paths:
    builtins.concatStringsSep ":" (map getBin paths);

  getExe' = pkg: bin: "${getOutPath pkg}/bin/${bin}";

  getExe = pkg:
    let
      meta = pkg.meta or { };
      pname = pkg.pname or (pkg.name or "<paquete>");
    in
      if builtins.isAttrs meta && builtins.hasAttr "mainProgram" meta
      then
        if meta.mainProgram == null
        then throw ("termuxpkgs.lib.getExe: '" + pname
                    + "' tiene meta.mainProgram = null")
        else "${getOutPath pkg}/bin/${meta.mainProgram}"
      else throw ("termuxpkgs.lib.getExe: '" + pname
                  + "' no declara meta.mainProgram; usa getExe' pkg nombre");

  # Hashes ficticios para forzar un primer error de hash en fetchurl/fetchzip.
  fakeSha256 = "0000000000000000000000000000000000000000000000000000000000000000";
  fakeSha512 = "00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000";
  fakeHash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";

  # --- makeOverridable / fixed-point --------------------------------------
  makeOverridable = f: origArgs:
    let
      result = f origArgs;
      overrideWith = newArgs:
        makeOverridable f
          (origArgs //
            (if builtins.isFunction newArgs
             then newArgs result
             else newArgs));
    in
      if builtins.isAttrs result
      then result // { override = overrideWith; }
      else result;

  fix = f: let x = f x; in x;
}
