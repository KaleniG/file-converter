# NixOS module: File Converter, and "Convert To" in the right-click menu of
# GNOME Files.
{ config, lib, pkgs, ... }:

let
  cfg = config.programs.file-converter;
  engine = what: lib.mkOption {
    type = lib.types.bool;
    default = true;
    description = "Whether File Converter can use ${what}.";
  };
in
{
  options.programs.file-converter = {
    enable = lib.mkEnableOption "File Converter, a GNOME app that converts files, also from the right-click menu of Files";

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ../package.nix {
        withOnlyOffice = cfg.onlyoffice.enable;
        withCalibre = cfg.calibre.enable;
        withPdf2docx = cfg.pdf2docx.enable;
        withOcr = cfg.ocr.enable;
      };
      defaultText = lib.literalExpression "pkgs.callPackage ./package.nix { ... }";
      description = "The File Converter package to install.";
    };

    # The largest programs it uses. Without one, what needs it disappears from the
    # app. They are not installed themselves: no launchers, no file associations.
    onlyoffice.enable = lib.mkOption {
      type = lib.types.bool;
      default = pkgs.stdenv.hostPlatform.isx86_64;
      defaultText = lib.literalMD "on, where there is ONLYOFFICE: on x86-64";
      description = "Whether File Converter can use ONLYOFFICE (1.6 GB, nothing if it is installed anyway): Word, Excel, PowerPoint and OpenDocument files.";
    };
    calibre.enable = engine "Calibre (0.3 GB): ebooks";
    pdf2docx.enable = engine "pdf2docx (1.4 GB): PDF to Word, ODT and Markdown";
    ocr.enable = engine "OCRmyPDF and Tesseract (0.2 GB): reading the text in pictures";
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [
      cfg.package
      pkgs.nautilus-python # lets Files load extensions written in Python
    ];

    # Where Files looks for both. GNOME's own module sets these too.
    environment.pathsToLink = [
      "/lib/nautilus/extensions-4"
      "/share/nautilus-python/extensions"
    ];
    environment.sessionVariables.NAUTILUS_4_EXTENSION_DIR =
      lib.mkDefault "${config.system.path}/lib/nautilus/extensions-4";
  };
}
