{
  description = "File Converter: a GNOME app that converts files, also from the right-click menu of Files";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        file-converter = pkgs.callPackage ./package.nix { };
        default = file-converter;
      });

      overlays.default = final: _prev: {
        file-converter = final.callPackage ./package.nix { };
      };

      # programs.file-converter.enable = true;  → the app and the right-click menu
      nixosModules.default = import ./nix/module.nix;

      checks = forAll (pkgs: {
        tests = pkgs.callPackage ./package.nix { runTests = true; };

        # syntax errors, undefined names, unused imports
        pyflakes = pkgs.runCommand "file-converter-pyflakes" { nativeBuildInputs = [ pkgs.python3Packages.pyflakes ]; } ''
          pyflakes ${./file_converter} ${./data} ${./tests}
          touch $out
        '';
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          # with the programs it runs, for the tests
          inputsFrom = [ self.checks.${pkgs.stdenv.hostPlatform.system}.tests ];
          inherit (self.checks.${pkgs.stdenv.hostPlatform.system}.tests) FILE_CONVERTER_FONTS;
        };
      });
    };
}
