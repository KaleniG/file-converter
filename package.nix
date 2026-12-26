{
  lib,
  python3Packages,
  wrapGAppsHook4,
  gobject-introspection,
  gtk4,
  libadwaita,
  # what does the converting
  ffmpeg,
  imagemagick,
  librsvg,
  img2pdf,
  vtracer,
  exiftool,
  _7zz,
}:

let
  appId = "io.github.kalenig.FileConverter";
  tools = [
    ffmpeg
    imagemagick
    librsvg
    img2pdf
    vtracer
    exiftool
    _7zz
  ];
in
python3Packages.buildPythonApplication {
  pname = "file-converter";
  version = "0.1.0";
  pyproject = true;

  # only what the app is made of, so editing the README doesn't rebuild it
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      ./file_converter
      ./data
      ./tests
    ];
  };

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.pygobject3 ];

  nativeBuildInputs = [
    wrapGAppsHook4
    gobject-introspection
  ];
  buildInputs = [
    gtk4
    libadwaita
  ];

  # real conversions, of files made on the spot
  nativeCheckInputs = [ python3Packages.unittestCheckHook ] ++ tools;
  unittestFlags = [
    "-s"
    "tests"
  ];

  # one wrapper: python's, with the GApps environment
  dontWrapGApps = true;
  preFixup = ''
    makeWrapperArgs+=("''${gappsWrapperArgs[@]}" --prefix PATH : ${lib.makeBinPath tools})
  '';

  postInstall = ''
    install -Dm644 data/${appId}.desktop -t $out/share/applications
    install -Dm644 data/icons/${appId}.svg -t $out/share/icons/hicolor/scalable/apps
    install -Dm644 data/icons/${appId}-symbolic.svg -t $out/share/icons/hicolor/symbolic/apps

    # The menu of Files reads what can become what from this table.
    install -Dm644 data/nautilus.py $out/share/nautilus-python/extensions/file-converter.py
    PYTHONPATH=. python3 -m file_converter.table > $out/share/file-converter-menu.json
    substituteInPlace $out/share/nautilus-python/extensions/file-converter.py \
      --replace-fail @command@ $out/bin/file-converter \
      --replace-fail @table@ $out/share/file-converter-menu.json
  '';

  meta = {
    description = "Convert videos, audio and images from the right-click menu of GNOME Files";
    homepage = "https://github.com/KaleniG/file-converter";
    mainProgram = "file-converter";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
