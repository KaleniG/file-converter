{
  lib,
  callPackage,
  writeText,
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
  pandoc,
  poppler-utils,
  ghostscript,
  libgxps,
  libredwg,
  assimp,
  libarchive,
  libreoffice,
  calibre,
  # fonts of the same widths as Microsoft's, or documents don't fit their pages
  carlito,
  caladea,
  liberation_ttf,
  qpdf, # only for the tests
  # The large ones can be left out. What needs them then disappears from the app.
  withLibreOffice ? true, # Word, Excel, PowerPoint and OpenDocument files
  withCalibre ? true, # ebooks
  withPdf2docx ? true, # PDF to Word, ODT and Markdown
  withOcr ? true, # reading the text in pictures
  # Minutes of real conversions, so only in `nix flake check`, not on every install.
  runTests ? false,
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
    pandoc
    poppler-utils
    ghostscript
    libgxps
    libredwg
    assimp
    libarchive
    python3Packages.weasyprint
    (callPackage ./nix/mat2.nix { })
  ]
  ++ lib.optional withLibreOffice libreoffice
  ++ lib.optional withCalibre calibre
  ++ lib.optional withPdf2docx python3Packages.pdf2docx
  ++ lib.optional withOcr (callPackage ./nix/ocrmypdf.nix { });

  fonts = writeText "file-converter-fonts.conf" ''
    <?xml version="1.0"?>
    <!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
    <fontconfig>
      <include ignore_missing="yes">/etc/fonts/fonts.conf</include>
      <dir>${carlito}/share/fonts</dir>
      <dir>${caladea}/share/fonts</dir>
      <dir>${liberation_ttf}/share/fonts</dir>
      <cachedir prefix="xdg">fontconfig</cachedir>
      <alias binding="same"><family>Calibri</family><accept><family>Carlito</family></accept></alias>
      <alias binding="same"><family>Cambria</family><accept><family>Caladea</family></accept></alias>
      <alias binding="same"><family>Arial</family><accept><family>Liberation Sans</family></accept></alias>
      <alias binding="same"><family>Times New Roman</family><accept><family>Liberation Serif</family></accept></alias>
      <alias binding="same"><family>Courier New</family><accept><family>Liberation Mono</family></accept></alias>
    </fontconfig>
  '';
in
python3Packages.buildPythonApplication {
  pname = "file-converter";
  version = "0.3.0";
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
  dependencies = with python3Packages; [
    pygobject3
    fonttools
    brotli # for WOFF2
    pyyaml
    tomli-w
  ];

  nativeBuildInputs = [
    wrapGAppsHook4
    gobject-introspection
  ];
  buildInputs = [
    gtk4
    libadwaita
  ];

  # real conversions, of files made on the spot
  doCheck = runTests;
  nativeCheckInputs = [ python3Packages.unittestCheckHook qpdf ] ++ tools;
  env.FILE_CONVERTER_FONTS = fonts; # for the tests
  unittestFlags = [
    "-s"
    "tests"
  ];

  # one wrapper: python's, with the GApps environment
  dontWrapGApps = true;
  preFixup = ''
    makeWrapperArgs+=("''${gappsWrapperArgs[@]}" --prefix PATH : ${lib.makeBinPath tools} \
      --set FILE_CONVERTER_FONTS ${fonts})
  '';

  postInstall = ''
    install -Dm644 data/${appId}.desktop -t $out/share/applications
    install -Dm644 data/icons/${appId}.svg -t $out/share/icons/hicolor/scalable/apps
    install -Dm644 data/icons/${appId}-symbolic.svg -t $out/share/icons/hicolor/symbolic/apps

    # The menu of Files reads what can become what from this table.
    install -Dm644 data/nautilus.py $out/share/nautilus-python/extensions/file-converter.py
    PATH=${lib.makeBinPath tools}:$PATH PYTHONPATH=. python3 -m file_converter.table > $out/share/file-converter-menu.json
    substituteInPlace $out/share/nautilus-python/extensions/file-converter.py \
      --replace-fail @command@ $out/bin/file-converter \
      --replace-fail @table@ $out/share/file-converter-menu.json
  '';

  meta = {
    description = "Convert nearly any file from the right-click menu of GNOME Files";
    homepage = "https://github.com/KaleniG/file-converter";
    mainProgram = "file-converter";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
