# The Python package-set overrides `mpm` needs, shared by both entry points.
#
# Kept in one file because those entry points are built by different commands:
# `nix-build` reads default.nix, while `nix build ./packaging/nix` reads the
# flake, and both must build the same set.
self: super: {
  click-extra = self.callPackage ./click-extra.nix { };

  # click-extra 10 declares `cloup>=4`, and the stable channel, 26.11, ships
  # 3.1.0. The unstable channels ship 4.0.0: drop this once the stable one does.
  cloup = self.callPackage ./cloup.nix { };

  extra-platforms = self.callPackage ./extra-platforms.nix { };
}
