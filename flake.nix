{
  description = "Metroidvania SNES slice: generated rooms + player + NPCs";

  nixConfig = {
    extra-substituters = [ "https://cache.nixos.org" ];
    extra-trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
    ];
  };

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs {
          inherit system;
          config.allowUnfreePredicate = pkg:
            builtins.elem (nixpkgs.lib.getName pkg) [ "libretro-snes9x" ];
        };
        py = pkgs.python3.withPackages (ps: [ ps.pillow ]);
      in
      {
        packages.rom = pkgs.stdenv.mkDerivation {
          pname = "metroidvania-snes";
          version = "0.1.0";
          src = ./.;
          nativeBuildInputs = [ pkgs.wla-dx pkgs.gnumake py ];
          buildPhase = ''
            make rom
          '';
          installPhase = ''
            mkdir -p $out
            cp build/metroidvania.sfc $out/
          '';
        };
        packages.default = self.packages.${system}.rom;

        devShells.default = pkgs.mkShell {
          name = "snes-dev-shell";
          buildInputs = [
            pkgs.wla-dx
            pkgs.gcc
            pkgs.mesen
            pkgs.libretro.snes9x
            pkgs.xvfb-run
            pkgs.imagemagick
            pkgs.gnumake
            pkgs.git
            py
          ];
          shellHook = ''
            echo "SNES dev shell: wla-dx + mesen + python3(pillow)"
            echo "  make generate  export snes_data/ from sample_build/"
            echo "  make rom       build/metroidvania.sfc"
            echo "  make test      validate ROM header/checksum/data"
            echo "  make run       play in mesen"
          '';
        };
      }
    );
}
