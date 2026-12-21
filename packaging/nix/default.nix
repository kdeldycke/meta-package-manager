# Install the newest meta-package-manager from a local checkout, ahead of the
# nixpkgs package (https://github.com/NixOS/nixpkgs/pull/506145 added it).
#
# Usage:
#   nix-env -f ./packaging/nix -i
#   nix-shell -p -f ./packaging/nix --run "mpm --version"
#
# Once nixpkgs ships the click-extra and extra-platforms releases mpm needs,
# and the click and cloup releases they need, the overlay below becomes
# unnecessary and this file reduces to a single callPackage.
{ pkgs ? import <nixpkgs> { } }:

let
  python3 = pkgs.python3.override {
    packageOverrides = import ./overlay.nix { inherit pkgs; };
  };
in
pkgs.callPackage ./package.nix {
  python3Packages = python3.pkgs;
  inherit (pkgs) lib fetchFromGitHub;
}
