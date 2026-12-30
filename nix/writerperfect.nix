# Visio, Publisher and CorelDRAW drawings to OpenDocument ones, with the libraries
# that LibreOffice opens them with. Not in nixpkgs.
{
  lib,
  stdenv,
  fetchurl,
  pkg-config,
  boost,
  icu,
  lcms2,
  libcdr,
  libmspub,
  libodfgen,
  librevenge,
  libvisio,
  libwpd,
  libwpg,
  libxml2,
  zlib,
}:

let
  # It gives up on Publisher files whose title and author can't be read, though it
  # says itself that they are not important enough for that.
  libmspub' = libmspub.overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      substituteInPlace src/lib/MSPUBParser.cpp \
        --replace-fail '  parseMetaData();' '  try { parseMetaData(); } catch (...) {}'
    '';
  });
in
stdenv.mkDerivation rec {
  pname = "writerperfect";
  version = "0.9.6";

  src = fetchurl {
    url = "mirror://sourceforge/libwpd/writerperfect/writerperfect-${version}/writerperfect-${version}.tar.xz";
    hash = "sha256-H+FiFFATqXhrIBy2lySy1V/yvyNUw80Yj9RGbn/DJOY=";
  };

  nativeBuildInputs = [ pkg-config ];
  buildInputs = [
    boost
    icu
    lcms2
    libcdr
    libmspub'
    libodfgen
    librevenge
    libvisio
    libwpd
    libwpg
    libxml2
    zlib
  ];

  configureFlags = [
    "--with-libodfgen"
    "--with-libcdr"
    "--with-libmspub"
    "--with-libvisio"
  ];
  enableParallelBuilding = true;

  meta = {
    description = "Converts Visio, Publisher and CorelDRAW drawings to OpenDocument";
    homepage = "https://libwpd.sourceforge.net/";
    license = with lib.licenses; [ lgpl21Plus mpl20 ];
    platforms = lib.platforms.linux;
  };
}
