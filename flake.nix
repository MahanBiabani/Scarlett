{
  description = "scarlett";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
  };

  outputs =
    { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      scarlett = pkgs.callPackage ./nix/package.nix { };
    in
    {
      packages.${system} = {
        default = scarlett;
        inherit scarlett;
      };

      devShells.${system}.default = pkgs.mkShell {
        inputsFrom = [ scarlett ];
        packages = with pkgs; [
          uv
          nodejs_20
          playwright-driver.browsers
        ];
      };
    };
}
