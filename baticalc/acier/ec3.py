"""Vérifications des barres en acier selon l'Eurocode 3 (NF EN 1993-1-1 et son annexe nationale).

Sections de classe 1 ou 2 (contrôlée), résistance en section, flambement par flexion (6.3.1),
déversement par la méthode générale (6.3.2.2) et interaction flexion + compression (6.3.3,
annexe B simplifiée). Efforts en kN et kN·m, longueurs en m, contraintes en MPa.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .profils import Profil

E = 210000.0     # MPa
G = 81000.0      # MPa
GAMMA_M0 = 1.0
GAMMA_M1 = 1.0
GAMMA_M2 = 1.25


@dataclass
class Acier:
    nuance: str = "S235"

    @property
    def fy(self) -> float:
        return {"S235": 235.0, "S275": 275.0, "S355": 355.0}[self.nuance]

    @property
    def fu(self) -> float:
        return {"S235": 360.0, "S275": 430.0, "S355": 490.0}[self.nuance]

    @property
    def eps(self) -> float:
        return math.sqrt(235.0 / self.fy)


def classe(p: Profil, acier: Acier, compression_ame: bool = False) -> int:
    """Classe de la section (semelle en console comprimée, âme en flexion ou en compression)."""
    e = acier.eps
    c_f = (p.b - p.tw - 2 * p.r) / 2 / p.tf
    c_w = (p.h - 2 * p.tf - 2 * p.r) / p.tw
    cf = 1 if c_f <= 9 * e else 2 if c_f <= 10 * e else 3 if c_f <= 14 * e else 4
    lim = (33, 38, 42) if compression_ame else (72, 83, 124)
    cw = 1 if c_w <= lim[0] * e else 2 if c_w <= lim[1] * e else 3 if c_w <= lim[2] * e else 4
    return max(cf, cw)


def _chi(lam: float, alpha: float, lam0: float = 0.2) -> float:
    if lam <= lam0:
        return 1.0
    phi = 0.5 * (1 + alpha * (lam - lam0) + lam ** 2)
    return min(1.0, 1 / (phi + math.sqrt(max(phi ** 2 - lam ** 2, 0.0))))


def courbes_flambement(p: Profil) -> tuple[float, float]:
    """Facteurs d'imperfection (axe fort, axe faible) des profilés laminés en I (tableau 6.2)."""
    if p.h / p.b > 1.2:
        return 0.21, 0.34       # courbes a / b
    return 0.34, 0.49           # courbes b / c


def flambement(p: Profil, acier: Acier, Lcr_y: float, Lcr_z: float) -> dict:
    fy = acier.fy
    Npl = p.A * fy * 1e3                                     # kN
    lam1 = 93.9 * acier.eps
    ly = Lcr_y / p.iy / lam1
    lz = Lcr_z / p.iz / lam1
    ay, az = courbes_flambement(p)
    return dict(Npl=Npl, lam_y=ly, lam_z=lz, chi_y=_chi(ly, ay), chi_z=_chi(lz, az))


def Mcr(p: Profil, L: float, C1: float = 1.13) -> float:
    """Moment critique de déversement (kN·m), charge au centre de cisaillement, k = kw = 1."""
    Ei = E * 1e3
    Gi = G * 1e3
    return C1 * math.pi ** 2 * Ei * p.Iz / L ** 2 * math.sqrt(p.Iw / p.Iz + L ** 2 * Gi * p.It / (math.pi ** 2 * Ei * p.Iz))


def deversement(p: Profil, acier: Acier, L: float, C1: float = 1.13) -> dict:
    Mpl = p.Wply * acier.fy * 1e3
    if L <= 0:
        return dict(Mcr=math.inf, lam_LT=0.0, chi_LT=1.0, Mb_Rd=Mpl / GAMMA_M1)
    mcr = Mcr(p, L, C1)
    lam = math.sqrt(Mpl / mcr)
    alpha = 0.21 if p.h / p.b <= 2 else 0.34            # méthode générale, profilés laminés
    chi = _chi(lam, alpha)
    return dict(Mcr=mcr, lam_LT=lam, chi_LT=chi, Mb_Rd=chi * Mpl / GAMMA_M1)


def section(p: Profil, acier: Acier, N: float, My: float, Vz: float) -> dict:
    """Résistance des sections (6.2) : N + My (6.36), effort tranchant (6.18), interaction M-V (6.30)."""
    fy = acier.fy * 1e3
    Npl = p.A * fy / GAMMA_M0
    Vpl = p.Avz * fy / math.sqrt(3) / GAMMA_M0
    rho = 0.0 if abs(Vz) <= 0.5 * Vpl else (2 * abs(Vz) / Vpl - 1) ** 2
    Mply = (p.Wply - rho * p.Avz ** 2 / (4 * p.tw)) * fy / GAMMA_M0
    n = abs(N) / Npl
    a = min((p.A - 2 * p.b * p.tf) / p.A, 0.5)
    MNy = Mply * min(1.0, (1 - n) / (1 - 0.5 * a))
    r = abs(My) / MNy if MNy > 0 else math.inf
    return dict(Npl=Npl, Vpl=Vpl, Mply=Mply, MNy=MNy, ratio_N=n, ratio_V=abs(Vz) / Vpl,
                ratio_section=max(r, abs(Vz) / Vpl, n))


def barre(p: Profil, acier: Acier, N: float, My: float, Vz: float, Lcr_y: float, Lcr_z: float, L_LT: float,
          Cmy: float = 0.9, CmLT: float = 0.9, C1: float = 1.13) -> dict:
    """Barre comprimée et fléchie (N > 0 en compression) : section, flambement, déversement et
    interaction (6.61) / (6.62) avec les coefficients kyy, kzy de l'annexe B (barres sensibles au déversement)."""
    s = section(p, acier, N, My, Vz)
    fb = flambement(p, acier, Lcr_y, Lcr_z)
    lt = deversement(p, acier, L_LT, C1)
    Nc = max(N, 0.0)
    ny = Nc / (fb["chi_y"] * fb["Npl"] / GAMMA_M1)
    nz = Nc / (fb["chi_z"] * fb["Npl"] / GAMMA_M1)
    ly, lz = fb["lam_y"], fb["lam_z"]
    kyy = Cmy * (1 + min(max(ly - 0.2, 0.0), 0.8) * ny)
    d = CmLT - 0.25
    if lz >= 0.4:
        kzy = max(1 - 0.1 * lz * nz / d, 1 - 0.1 * nz / d)
    else:
        kzy = min(0.6 + lz, 1 - 0.1 * lz * nz / d)
    m = abs(My) / lt["Mb_Rd"]
    r61 = ny + kyy * m
    r62 = nz + kzy * m
    return dict(**{k: round(v, 3) for k, v in fb.items()}, chi_LT=round(lt["chi_LT"], 3),
                lam_LT=round(lt["lam_LT"], 3), Mcr=round(lt["Mcr"], 1), Mb_Rd=round(lt["Mb_Rd"], 2),
                Mpl_Rd=round(s["Mply"], 2), Vpl_Rd=round(s["Vpl"], 1),
                ratio_section=round(s["ratio_section"], 3), ratio_V=round(s["ratio_V"], 3),
                ratio_661=round(r61, 3), ratio_662=round(r62, 3),
                ratio=round(max(s["ratio_section"], r61, r62), 3), classe=classe(p, acier))


def tirant(aire: float, acier: Acier, N: float) -> dict:
    """Tirant fileté (contreventement) : Nt,Rd = 0,9 As fu / γM2."""
    Nrd = 0.9 * aire * acier.fu * 1e3 / GAMMA_M2
    return dict(Nt_Rd=round(Nrd, 1), ratio=round(abs(N) / Nrd, 3))
