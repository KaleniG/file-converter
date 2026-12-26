# mat2, with its tests fixed for newer versions of exiftool: those also report the
# (default) orientation of JPEG XL pictures, which the tests take for left-over
# metadata.
{ python3Packages }:

python3Packages.toPythonApplication (python3Packages.mat2.overridePythonAttrs (old: {
  postPatch = (old.postPatch or "") + ''
    sed -i "/^class JXLParser/,/Megapixels'}/ s/'Megapixels'}/'Megapixels', 'Orientation'}/" \
      libmat2/images.py
  '';
}))
