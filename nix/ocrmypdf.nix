# OCRmyPDF with only the languages the app offers: all of them would be a gigabyte.
{ python3Packages, tesseract }:

python3Packages.toPythonApplication (
  (python3Packages.ocrmypdf.override {
    tesseract = tesseract.override {
      enableLanguages = [ "eng" "ita" "osd" ]; # osd: which way up a page is
    };
  }).overridePythonAttrs { doCheck = false; }
)
