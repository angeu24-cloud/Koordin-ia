"""Hangars et préaux en charpente métallique : portiques à deux versants, pannes, contreventement, pieds de poteaux.

Démarche (Eurocodes 0, 1 et 3) :
  1. charges : couverture, pannes, poids propre, entretien de toiture (catégorie H), vent EC1 (qp, cpe/cpi ou
     cp,net pour un préau) ;
  2. analyse élastique au premier ordre du portique plan (méthode des déplacements, barres découpées) avec
     les défauts d'aplomb équivalents (5.3.2) ; facteur de flambement global αcr par analyse de stabilité
     linéaire (matrice de rigidité géométrique) ; amplification des effets si 3 ≤ αcr < 10 (5.2.2) ;
  3. vérification des poteaux et traverses (section, flambement, déversement, interaction) et des flèches,
     choix automatique de la paire de profilés la plus légère ;
  4. pannes (flexion déviée, liernes, soulèvement), contreventement (croix de Saint-André en ronds), pieds de
     poteaux (platine, tiges d'ancrage) et réactions sur fondations ;
  5. métré de la charpente (kg par repère, kg/m²) et de la couverture.
Unités : kN, m (kN/m², kN·m).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from . import ec3
from .profils import RONDS, Profil, gamme, profil, rond_aire
from .vent import cp_net_preau, cpe_murs, cpe_toiture_2_versants, qp as qp_vent

E_KN = ec3.E * 1e3   # kN/m²


@dataclass
class Hangar:
    """Données d'un hangar (bâtiment fermé) ou d'un préau (toiture ouverte) à portiques à deux versants."""
    portee: float                      # entraxe des poteaux d'un portique (m)
    hauteur: float                     # hauteur des poteaux (sous traverse, au droit des poteaux) (m)
    longueur: float                    # longueur du bâtiment (m)
    pente: float = 10.0                # pente des versants (%)
    entraxe: float = 5.0               # écartement des portiques (m)
    type: str = "ferme"                # "ferme" (bardé) ou "preau" (ouvert sur tous les côtés)
    debord: float = 0.0                # débord de toiture au-delà des poteaux (m), chaque côté
    pieds: str = "encastres"           # "encastres" ou "articules"
    acier: str = "S235"
    famille_poteau: str | None = None    # "HEA", "IPE" ; None = les deux (le plus léger)
    famille_traverse: str = "IPE"
    poteau: str | None = None          # profilé imposé
    traverse: str | None = None
    panne: str | None = None
    # charges
    g_couverture: float = 0.12         # bac acier + accessoires (kN/m² de versant)
    g_divers: float = 0.0              # faux plafond, luminaires, panneaux… (kN/m² de versant)
    q_toiture: float = 0.40            # entretien, catégorie H (kN/m² en projection horizontale)
    vb: float = 28.0                   # vitesse de référence du vent (m/s)
    terrain: str = "II"
    # pannes et maintiens
    entraxe_pannes: float = 1.50       # maximal, le long du versant (m)
    liernes: int = 1                   # nombre de liernes par travée de panne
    bracons: float | None = None       # entraxe des bracons de traverse (m) ; défaut = entraxe des pannes
    stabilite_long: str | None = None  # "croix" (contreventement) ou "encastrement" (poteaux en axe faible)
    fleche_traverse: float = 200.0     # L / …
    deplacement_tete: float = 150.0    # h / …

    def __post_init__(self):
        if self.type not in ("ferme", "preau"):
            raise ValueError("type : « ferme » ou « preau »")
        if self.pieds not in ("encastres", "articules"):
            raise ValueError("pieds : « encastres » ou « articules »")
        if self.stabilite_long is None:
            self.stabilite_long = "encastrement" if self.type == "preau" and self.pieds == "encastres" else "croix"
        if min(self.portee, self.hauteur, self.longueur, self.entraxe) <= 0:
            raise ValueError("dimensions strictement positives attendues")

    @property
    def alpha(self) -> float:
        return math.atan(self.pente / 100)

    @property
    def h_faitage(self) -> float:
        return self.hauteur + self.portee / 2 * self.pente / 100

    @property
    def L_versant(self) -> float:
        return self.portee / 2 / math.cos(self.alpha)

    @property
    def n_portiques(self) -> int:
        return max(2, math.ceil(self.longueur / self.entraxe - 1e-6) + 1)

    @property
    def entraxe_reel(self) -> float:
        return self.longueur / (self.n_portiques - 1)


@dataclass
class HangarResult:
    hangar: dict
    vent: dict
    charges: dict
    portique: dict
    pannes: dict
    contreventement: dict
    pieds: dict
    reactions: dict
    metre: dict
    ok: bool
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ portique plan
NDIV_POT = 6
NDIV_TRAV = 10


def _geometry(h: Hangar):
    L, hc, hr = h.portee, h.hauteur, h.h_faitage
    nodes = [(0.0, hc * k / NDIV_POT) for k in range(NDIV_POT + 1)]                     # poteau gauche, pied → tête
    nodes += [(L / 2 * k / NDIV_TRAV, hc + (hr - hc) * k / NDIV_TRAV) for k in range(1, NDIV_TRAV + 1)]
    nodes += [(L / 2 + L / 2 * k / NDIV_TRAV, hr - (hr - hc) * k / NDIV_TRAV) for k in range(1, NDIV_TRAV + 1)]
    nodes += [(L, hc * (NDIV_POT - k) / NDIV_POT) for k in range(1, NDIV_POT + 1)]       # poteau droit, tête → pied
    n = len(nodes)
    groups = {"poteau_g": [], "traverse_g": [], "traverse_d": [], "poteau_d": []}
    elems = []
    for i in range(n - 1):
        if i < NDIV_POT:
            g = "poteau_g"
        elif i < NDIV_POT + NDIV_TRAV:
            g = "traverse_g"
        elif i < NDIV_POT + 2 * NDIV_TRAV:
            g = "traverse_d"
        else:
            g = "poteau_d"
        groups[g].append(len(elems))
        elems.append((i, i + 1, g))
    idx = dict(pied_g=0, genou_g=NDIV_POT, faitage=NDIV_POT + NDIV_TRAV,
               genou_d=NDIV_POT + 2 * NDIV_TRAV, pied_d=n - 1)
    return nodes, elems, groups, idx


def _k_local(E, A, I, L):
    a, b, c, d = E * A / L, 12 * E * I / L ** 3, 6 * E * I / L ** 2, E * I / L
    return np.array([[a, 0, 0, -a, 0, 0], [0, b, c, 0, -b, c], [0, c, 4 * d, 0, -c, 2 * d],
                     [-a, 0, 0, a, 0, 0], [0, -b, -c, 0, b, -c], [0, c, 2 * d, 0, -c, 4 * d]])


def _kg_local(N, L):
    """Matrice de rigidité géométrique (N > 0 en traction)."""
    f = N / L
    return f * np.array([[0, 0, 0, 0, 0, 0], [0, 6 / 5, L / 10, 0, -6 / 5, L / 10],
                         [0, L / 10, 2 * L ** 2 / 15, 0, -L / 10, -L ** 2 / 30], [0, 0, 0, 0, 0, 0],
                         [0, -6 / 5, -L / 10, 0, 6 / 5, -L / 10], [0, L / 10, -L ** 2 / 30, 0, -L / 10, 2 * L ** 2 / 15]])


def _rot(c, s):
    T = np.zeros((6, 6))
    r = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
    T[:3, :3] = r
    T[3:, 3:] = r
    return T


class Portique:
    def __init__(self, h: Hangar, pot: Profil, trav: Profil):
        self.h, self.pot, self.trav = h, pot, trav
        self.nodes, self.elems, self.groups, self.idx = _geometry(h)
        n = len(self.nodes)
        self.ndof = 3 * n
        K = np.zeros((self.ndof, self.ndof))
        self.data = []
        for i, j, g in self.elems:
            (xi, yi), (xj, yj) = self.nodes[i], self.nodes[j]
            L = math.hypot(xj - xi, yj - yi)
            c, s = (xj - xi) / L, (yj - yi) / L
            sec = pot if g.startswith("poteau") else trav
            k = _k_local(E_KN, sec.A, sec.Iy, L)
            T = _rot(c, s)
            dof = [3 * i, 3 * i + 1, 3 * i + 2, 3 * j, 3 * j + 1, 3 * j + 2]
            K[np.ix_(dof, dof)] += T.T @ k @ T
            self.data.append((dof, k, T, L, g))
        fixed_dirs = (0, 1, 2) if h.pieds == "encastres" else (0, 1)
        fixed = [3 * self.idx[p] + d for p in ("pied_g", "pied_d") for d in fixed_dirs]
        self.free = [d for d in range(self.ndof) if d not in fixed]
        self.K = K

    def solve(self, F: np.ndarray):
        U = np.zeros(self.ndof)
        U[self.free] = np.linalg.solve(self.K[np.ix_(self.free, self.free)], F[self.free])
        R = self.K @ U - F
        forces = [k @ (T @ U[dof]) for dof, k, T, _, _ in self.data]
        return U, R, forces

    def alpha_cr(self, forces) -> float:
        Kg = np.zeros((self.ndof, self.ndof))
        for (dof, _, T, L, _), f in zip(self.data, forces):
            N_trac = -f[0]
            Kg[np.ix_(dof, dof)] += T.T @ _kg_local(N_trac, L) @ T
        Kf = self.K[np.ix_(self.free, self.free)]
        Gf = -Kg[np.ix_(self.free, self.free)]
        if not np.any(np.abs(Gf) > 1e-9):
            return math.inf
        mu = np.linalg.eigvals(np.linalg.solve(Kf, Gf))
        mu = mu[np.abs(mu.imag) < 1e-9].real
        mu = mu[mu > 1e-12]
        return float(1 / mu.max()) if len(mu) else math.inf


def _loads(h: Hangar, P: Portique, case: dict) -> np.ndarray:
    """Vecteur des forces nodales pour un cas de charge élémentaire.

    case : {"vert": (qg, qd)} charges verticales sur versants gauche/droit (kN/m en projection horizontale, + vers le bas)
           {"normal": (pg, pd)} pressions normales aux versants (kN/m de projection horizontale, + vers la toiture)
           {"murs": (wg, wd)} pression horizontale sur les poteaux (kN/m, + dans le sens x)
           {"horiz_tete": H} force horizontale répartie aux deux genoux (défaut d'aplomb)
    """
    F = np.zeros(P.ndof)
    t = math.tan(h.alpha)
    L2 = h.portee / 2
    dx = L2 / NDIV_TRAV

    def add(nd, fx, fy, m=0.0):
        F[3 * nd] += fx
        F[3 * nd + 1] += fy
        F[3 * nd + 2] += m

    g0, gf = P.idx["genou_g"], P.idx["faitage"]
    for side, start, sgn in ((0, g0, 1), (1, gf, -1)):
        qv = case.get("vert", (0, 0))[side]
        pn = case.get("normal", (0, 0))[side]
        for k in range(NDIV_TRAV + 1):
            w = dx if 0 < k < NDIV_TRAV else dx / 2
            nd = start + k
            add(nd, sgn * pn * t * w, -(qv + pn) * w)
    # débords : effort et moment rapportés aux genoux
    if h.debord > 0:
        for side, nd, sgn in ((0, g0, 1), (1, P.idx["genou_d"], -1)):
            q = case.get("vert", (0, 0))[side] + case.get("normal", (0, 0))[side]
            add(nd, 0.0, -q * h.debord, sgn * q * h.debord ** 2 / 2)
    wg, wd = case.get("murs", (0, 0))
    dz = h.hauteur / NDIV_POT
    for k in range(1, NDIV_POT + 1):
        w = dz if k < NDIV_POT else dz / 2
        add(k, wg * w, 0.0)
        add(P.idx["pied_d"] - k, wd * w, 0.0)
    Hh = case.get("horiz_tete", 0.0)
    if Hh:
        add(g0, Hh / 2, 0.0)
        add(P.idx["genou_d"], Hh / 2, 0.0)
    return F


def charges(h: Hangar) -> dict:
    """Charges élémentaires sur un portique courant (kN/m) et cas de vent retenus."""
    e = h.entraxe_reel
    ca = math.cos(h.alpha)
    v = qp_vent(h.h_faitage, h.vb, h.terrain)
    q = v["qp"]
    g_pannes_m2 = 0.10                                        # estimé, recalculé après choix des pannes
    G_toit = (h.g_couverture + h.g_divers + g_pannes_m2) / ca * e   # kN/m en projection horizontale
    Q_toit = h.q_toiture * e
    cases = {}
    if h.type == "preau":
        down, up = cp_net_preau(math.degrees(h.alpha))
        cases["W_pression"] = {"normal": (down * q * e, down * q * e)}
        cases["W_soulevement"] = {"normal": (up * q * e, up * q * e)}
        cases["W_dissymetrique"] = {"normal": (up * q * e, 0.0)}
        cp = dict(cp_net_pression=down, cp_net_depression=up)
    else:
        w_dep, w_pr, lee = cpe_toiture_2_versants(math.degrees(h.alpha))
        D, Ez = cpe_murs(h.h_faitage, h.portee)
        for cpi, tag in ((0.2, "cpi+0,2"), (-0.3, "cpi-0,3")):
            cases[f"W_transversal_depression_{tag}"] = {
                "normal": ((w_dep - cpi) * q * e, (lee - cpi) * q * e),
                "murs": ((D - cpi) * q * e, -(Ez - cpi) * q * e)}
            cases[f"W_transversal_pression_{tag}"] = {
                "normal": ((w_pr - cpi) * q * e, (lee - cpi) * q * e),
                "murs": ((D - cpi) * q * e, -(Ez - cpi) * q * e)}
        # vent sur pignon : toiture en dépression (zones F-G-H, θ = 90°), cpi +0,2
        cases["W_long_depression"] = {"normal": ((-0.9 - 0.2) * q * e, (-0.9 - 0.2) * q * e)}
        cp = dict(cpe_versant_vent_dep=w_dep, cpe_versant_vent_pr=w_pr, cpe_versant_sous_vent=lee,
                  cpe_D=D, cpe_E=Ez, cpi=(0.2, -0.3), cpe_pignon_toiture=-0.9)
    return dict(e=e, G_toit=G_toit, Q_toit=Q_toit, g_pannes_m2=g_pannes_m2, vent=v, cp=cp, cas_vent=cases)


def _imperfection(h: Hangar, V_tot: float) -> float:
    """Force horizontale équivalente au défaut d'aplomb global φ·V (5.3.2)."""
    ah = min(1.0, max(2 / 3, 2 / math.sqrt(h.hauteur)))
    am = math.sqrt(0.5 * (1 + 1 / 2))
    return ah * am / 200 * V_tot


def _combos(ch: dict) -> dict:
    """Combinaisons EC0 (toiture catégorie H : ψ0 = 0, Q n'accompagne pas le vent)."""
    out = {"ELU 1,35G+1,5Q": dict(elu=True, fG=1.35, fQ=1.5, w=None, fW=0.0)}
    for name, c in ch["cas_vent"].items():
        up = sum(c.get("normal", (0, 0))) < 0
        fG = 1.0 if up else 1.35
        out[f"ELU {'G' if up else '1,35G'}+1,5{name}"] = dict(elu=True, fG=fG, fQ=0.0, w=name, fW=1.5)
    out["ELS G+Q"] = dict(elu=False, fG=1.0, fQ=1.0, w=None, fW=0.0)
    for name in ch["cas_vent"]:
        out[f"ELS G+{name}"] = dict(elu=False, fG=1.0, fQ=0.0, w=name, fW=1.0)
    return out


def analyse(h: Hangar, pot: Profil, trav: Profil, ch: dict, avec_acr: bool = True) -> dict:
    """Efforts enveloppes par barre, αcr, flèches et réactions pour toutes les combinaisons."""
    P = Portique(h, pot, trav)
    G = ch["G_toit"]
    pp_trav = trav.g / math.cos(h.alpha)
    combos = _combos(ch)
    res = {}
    alpha_min = math.inf
    for name, c in combos.items():
        case = {"vert": [c["fG"] * (G + pp_trav) + c["fQ"] * ch["Q_toit"]] * 2}
        if c["w"]:
            wc = ch["cas_vent"][c["w"]]
            case["normal"] = tuple(c["fW"] * v for v in wc.get("normal", (0, 0)))
            case["murs"] = tuple(c["fW"] * v for v in wc.get("murs", (0, 0)))
        V_tot = sum(case["vert"]) * h.portee / 2 + sum(case.get("normal", (0, 0))) * h.portee / 2
        F = _loads(h, P, case)
        # poids propre des poteaux
        for k in range(1, NDIV_POT + 1):
            w = h.hauteur / NDIV_POT * (1 if k < NDIV_POT else 0.5)
            F[3 * k + 1] -= c["fG"] * pot.g * w
            F[3 * (P.idx["pied_d"] - k) + 1] -= c["fG"] * pot.g * w
        if c["elu"]:
            sgn = 1.0 if sum(case.get("murs", (0, 0))) >= 0 else -1.0
            F += _loads(h, P, {"horiz_tete": sgn * _imperfection(h, abs(V_tot))})
        U, R, forces = P.solve(F)
        acr = P.alpha_cr(forces) if c["elu"] and avec_acr else math.inf
        if c["elu"]:
            alpha_min = min(alpha_min, acr)
        amp = 1.0 if acr >= 10 else (1 / (1 - 1 / acr) if acr > 1.01 else 1e6)
        grp = {}
        for g, ids in P.groups.items():
            Ms = [abs(forces[i][2]) for i in ids] + [abs(forces[i][5]) for i in ids]
            grp[g] = dict(M=max(Ms) * amp, N=max(forces[i][0] for i in ids), N_trac=max(-forces[i][0] for i in ids),
                          V=max(max(abs(forces[i][1]), abs(forces[i][4])) for i in ids),
                          M_pied=abs(forces[ids[0]][2]) * amp if g.startswith("poteau") else 0.0,
                          M_tete=abs(forces[ids[-1]][5]) * amp if g.startswith("poteau") else 0.0,
                          M_sign_pied=forces[ids[0]][2] if g == "poteau_g" else -forces[ids[-1]][5] if g == "poteau_d" else 0.0,
                          M_sign_tete=-forces[ids[-1]][5] if g == "poteau_g" else forces[ids[0]][2] if g == "poteau_d" else 0.0)
        ig, idr = P.idx["pied_g"], P.idx["pied_d"]
        k_l = P.idx["genou_g"]
        res[name] = dict(elu=c["elu"], alpha_cr=acr, amplification=amp, barres=grp,
                         fleche_faitage_mm=abs(U[3 * P.idx["faitage"] + 1]) * 1000,
                         deplacement_tete_mm=max(abs(U[3 * k_l]), abs(U[3 * P.idx["genou_d"]])) * 1000,
                         reactions={"gauche": dict(N=R[3 * ig + 1], H=R[3 * ig], M=R[3 * ig + 2]),
                                    "droite": dict(N=R[3 * idr + 1], H=R[3 * idr], M=R[3 * idr + 2])})
    return dict(combos=res, alpha_cr=alpha_min)


def _c1_poteau(M1: float, M2: float) -> float:
    """C1 pour un diagramme linéaire (ψ = M_petit / M_grand), formule de l'ancienne ENV 1993-1-1 annexe F."""
    big, small = (M1, M2) if abs(M1) >= abs(M2) else (M2, M1)
    psi = small / big if big else 1.0
    return min(2.7, 1.88 - 1.40 * psi + 0.52 * psi ** 2)


def verif_portique(h: Hangar, pot: Profil, trav: Profil, ch: dict, avec_acr: bool = True) -> dict:
    an = analyse(h, pot, trav, ch, avec_acr)
    a = ec3.Acier(h.acier)
    bracons = h.bracons or h.L_versant / math.ceil(h.L_versant / h.entraxe_pannes - 1e-6)   # au droit des pannes
    worst = {"poteau": None, "traverse": None}
    for name, c in an["combos"].items():
        if not c["elu"]:
            continue
        for g in ("poteau_g", "poteau_d"):
            b = c["barres"][g]
            Lcr_y = h.hauteur          # longueur d'épure (effets du 2nd ordre pris par l'amplification)
            C1 = _c1_poteau(b["M_sign_pied"], b["M_sign_tete"]) if h.pieds == "encastres" else 1.77
            r = ec3.barre(pot, a, b["N"], b["M"], b["V"], Lcr_y, h.hauteur, h.hauteur, C1=C1)
            if worst["poteau"] is None or r["ratio"] > worst["poteau"]["ratio"]:
                worst["poteau"] = dict(r, combinaison=name, NEd=round(b["N"], 2), MEd=round(b["M"], 2),
                                       VEd=round(b["V"], 2), C1=round(C1, 2))
        for g in ("traverse_g", "traverse_d"):
            b = c["barres"][g]
            r = ec3.barre(trav, a, b["N"], b["M"], b["V"], h.L_versant, bracons, bracons, C1=1.13)
            if worst["traverse"] is None or r["ratio"] > worst["traverse"]["ratio"]:
                worst["traverse"] = dict(r, combinaison=name, NEd=round(b["N"], 2), MEd=round(b["M"], 2),
                                         VEd=round(b["V"], 2))
    els = [c for c in an["combos"].values() if not c["elu"]]
    f = max(c["fleche_faitage_mm"] for c in els)
    d = max(c["deplacement_tete_mm"] for c in els)
    f_lim = h.portee * 1000 / h.fleche_traverse
    d_lim = h.hauteur * 1000 / h.deplacement_tete
    ok = (worst["poteau"]["ratio"] <= 1 and worst["traverse"]["ratio"] <= 1 and f <= f_lim and d <= d_lim
          and an["alpha_cr"] >= 3)
    return dict(poteau=dict(worst["poteau"], profil=pot.nom), traverse=dict(worst["traverse"], profil=trav.nom),
                alpha_cr=round(an["alpha_cr"], 2), fleche_mm=round(f, 1), fleche_lim_mm=round(f_lim, 1),
                deplacement_mm=round(d, 1), deplacement_lim_mm=round(d_lim, 1), bracons_m=round(bracons, 2),
                ok=ok, _analyse=an)


def _n_poteau(an: dict) -> float:
    return max(c["barres"][g]["N"] for c in an["combos"].values() if c["elu"] for g in ("poteau_g", "poteau_d"))


def choisir_profils(h: Hangar, ch: dict) -> tuple[dict, list[str]]:
    """Paire poteau / traverse la plus légère satisfaisant le portique et, pour des poteaux en console,
    la stabilité longitudinale (flexion en axe faible)."""
    notes = []
    pots = [profil(h.poteau)] if h.poteau else (gamme(h.famille_poteau) if h.famille_poteau
                                                 else gamme("HEA") + gamme("IPE"))
    travs = [profil(h.traverse)] if h.traverse else gamme(h.famille_traverse)
    pairs = sorted(((p, t) for p in pots for t in travs),
                   key=lambda pt: 2 * h.hauteur * pt[0].masse + 2 * h.L_versant * pt[1].masse)
    best, best_r = None, math.inf
    for p, t in pairs:
        v = verif_portique(h, p, t, ch, avec_acr=False)      # 1er ordre : l'amplification ne peut qu'augmenter les taux
        if v["ok"]:
            v = verif_portique(h, p, t, ch)
        r = max(v["poteau"]["ratio"], v["traverse"]["ratio"])
        if h.stabilite_long == "encastrement":
            cv = contreventement(h, ch, p, _n_poteau(v["_analyse"]))
            v["ok"] = v["ok"] and cv["ok"]
            r = max(r, cv["ratio"])
        if v["ok"]:
            return v, notes
        if r < best_r:
            best, best_r = v, r
    notes.append("Aucune paire de profilés ne satisfait toutes les vérifications : résultats donnés pour la plus "
                 "favorable, à reprendre (portée, entraxe, nuance S355, jarrets).")
    return best, notes


# ------------------------------------------------------------------ pannes
def pannes(h: Hangar, ch: dict) -> dict:
    a = ec3.Acier(h.acier)
    q = ch["vent"]["qp"]
    n_int = math.ceil(h.L_versant / h.entraxe_pannes - 1e-6)
    e = h.L_versant / n_int
    L = h.entraxe_reel
    ca, sa = math.cos(h.alpha), math.sin(h.alpha)
    cp_down = 0.6 if h.type == "preau" else 0.2 + 0.3          # pression locale nette
    cp_up = -1.6 if h.type == "preau" else -1.2 - 0.2          # dépression locale nette (zones de rive)
    cands = [profil(h.panne)] if h.panne else gamme("IPE")
    Lz = L / (h.liernes + 1)
    out = None
    for p in cands:
        g = (h.g_couverture + h.g_divers) * e + p.g              # par ml de panne
        gn, gt = g * ca, g * sa
        Qn, Qt = h.q_toiture * e * ca * ca, h.q_toiture * e * ca * sa
        Wd, Wu = cp_down * q * e, cp_up * q * e
        qd_n = 1.35 * gn + 1.5 * max(Qn, Wd)
        qd_t = 1.35 * gt + 1.5 * (Qt if Qn >= Wd else 0.0)
        qu_n = 1.0 * gn + 1.5 * Wu
        My_d, Mz_d = qd_n * L ** 2 / 8, qd_t * Lz ** 2 / 8
        My_u = abs(qu_n) * L ** 2 / 8 if qu_n < 0 else 0.0
        fy = a.fy * 1e3
        Mz_rd = p.Wplz * fy
        lt_u = ec3.deversement(p, a, Lz, C1=1.13)               # semelle inférieure comprimée, maintenue aux liernes
        r_d = My_d / (p.Wply * fy) + Mz_d / Mz_rd
        r_u = My_u / lt_u["Mb_Rd"] + (gt * Lz ** 2 / 8) / Mz_rd
        fl = 5 * (gn + Qn) * L ** 4 / (384 * E_KN * p.Iy) * 1000
        fl_lim = L * 1000 / 200
        r = max(r_d, r_u)
        out = dict(profil=p.nom, entraxe_m=round(e, 3), portee_m=round(L, 3), nb_par_versant=n_int + 1,
                   liernes=h.liernes, q_elu_descendant=round(qd_n, 2), q_elu_soulevement=round(qu_n, 2),
                   My_Ed=round(max(My_d, My_u), 2), Mz_Ed=round(Mz_d, 2), Mpl_y_Rd=round(p.Wply * fy, 2),
                   Mb_Rd_soulevement=round(lt_u["Mb_Rd"], 2), ratio_descendant=round(r_d, 3),
                   ratio_soulevement=round(r_u, 3), ratio=round(r, 3), fleche_mm=round(fl, 1), fleche_lim_mm=round(fl_lim, 1),
                   cp_local=(cp_down, cp_up), ok=r <= 1 and fl <= fl_lim, masse_kg_m=round(p.masse, 2))
        if out["ok"]:
            break
    return out


# ------------------------------------------------------------------ contreventement / stabilité longitudinale
def contreventement(h: Hangar, ch: dict, pot: Profil, N_pot: float) -> dict:
    a = ec3.Acier(h.acier)
    q = ch["vent"]["qp"]
    A_pignon = h.portee * h.hauteur + h.portee * (h.h_faitage - h.hauteur) / 2
    if h.type == "preau":
        # préau : vent sur la tranche de la toiture et frottement (EC1 7.5) + rive de toiture
        F = 1.5 * (0.04 * q * 2 * h.L_versant * h.longueur + 1.3 * q * h.portee * (h.h_faitage - h.hauteur + 0.3))
    else:
        D, Ez = cpe_murs(h.portee, h.longueur)
        F = 1.5 * (D - Ez) * q * A_pignon / 2               # moitié du pignon reprise en tête par la poutre au vent
    out = dict(F_long_ELU_kN=round(F, 2), systeme=h.stabilite_long)
    if h.stabilite_long == "encastrement":
        n_pot = 2 * h.n_portiques
        Fc = F / n_pot
        Mz = Fc * h.h_faitage
        fb = ec3.flambement(pot, a, h.hauteur, 2 * h.hauteur)
        Mz_rd = pot.Wplz * a.fy * 1e3
        r = N_pot / (fb["chi_z"] * fb["Npl"]) + 1.5 * Mz / Mz_rd   # kzz ≈ 1,5 (prudent, flexion en axe faible)
        out.update(F_par_poteau_kN=round(Fc, 2), Mz_pied_kNm=round(Mz, 2), Mz_Rd=round(Mz_rd, 2),
                   chi_z=round(fb["chi_z"], 3), ratio=round(r, 3), ok=r <= 1,
                   description="Poteaux encastrés en pied dans les deux directions (stabilité longitudinale en console)")
        return out
    # croix de Saint-André en ronds filetés : poutre au vent en toiture (travées de rive) et palées verticales
    e = h.entraxe_reel
    V_pav = F / 2                                           # effort tranchant max dans la poutre au vent
    a_panel = h.L_versant / max(1, round(h.L_versant / (2 * h.entraxe_pannes)))
    th_t = math.atan2(a_panel, e)
    N_toit = V_pav / math.cos(th_t)
    th_v = math.atan2(h.hauteur, e)
    N_pal = (F / 2) / math.cos(th_v)                        # une palée par long-pan
    def rond(N):
        for d in RONDS:
            t = ec3.tirant(rond_aire(d), a, N)
            if t["ratio"] <= 1 and d >= 12:
                return d, t
        return RONDS[-1], ec3.tirant(rond_aire(RONDS[-1]), a, N)
    d_t, t_t = rond(N_toit)
    d_v, t_v = rond(N_pal)
    out.update(poutre_au_vent=dict(N_diag_kN=round(N_toit, 2), rond=f"Ø{d_t}", **t_t, panneau_m=round(a_panel, 2)),
               palees=dict(N_diag_kN=round(N_pal, 2), rond=f"Ø{d_v}", **t_v),
               ok=t_t["ratio"] <= 1 and t_v["ratio"] <= 1,
               description="Croix de Saint-André en ronds filetés (tendeurs) dans les deux travées de rive : "
                           "poutre au vent en toiture et palées de stabilité sur chaque long-pan")
    return out


# ------------------------------------------------------------------ pieds de poteaux
TIGES = [(16, 157), (20, 245), (24, 353), (27, 459), (30, 561), (36, 817)]   # Ø, As (mm²)


def pieds(h: Hangar, pot: Profil, an: dict, fck: float = 25.0) -> dict:
    """Platine et tiges d'ancrage : efforts concomitants de chaque combinaison ELU, configurations essayées de la
    plus simple à la plus forte (classe 4.6 puis 8.8, 2 puis 3 tiges par côté, platine débordant de 100 à 200 mm)."""
    a = ec3.Acier(h.acier)
    elu = [c["reactions"][s] for c in an["combos"].values() if c["elu"] for s in ("gauche", "droite")]
    Nc = max(r["N"] for r in elu)
    Nt = max(0.0, -min(r["N"] for r in elu))
    Hm = max(abs(r["H"]) for r in elu)
    Mm = max(abs(r["M"]) for r in elu)
    fy = a.fy * 1e3
    fjd = 2 / 3 * 1.5 * fck / 1.5 * 1e3               # kN/m² : βj·kj·fck/γc, βj = 2/3, kj = 1,5
    bp = math.ceil((pot.b + 0.10) / 0.05) * 0.05
    encastre = h.pieds == "encastres"
    configs = []
    for classe, fub in (("4.6", 400), ("8.8", 800)):
        for nps in ((2, 3) if encastre else (1,)):
            for over in ((0.10, 0.15, 0.20) if encastre else (0.05,)):
                for d, As in TIGES:
                    configs.append((classe, fub, nps, over, d, As))
    best = None
    for classe, fub, nps, over, d, As in configs:
        n = 2 * nps
        hp = math.ceil((pot.h + 2 * over) / 0.05) * 0.05
        lev = hp - 0.10 if encastre else 0.0
        T_tige = Nb = 0.0
        for r in elu:
            if encastre:
                T_side = max(0.0, abs(r["M"]) / lev - r["N"] / 2)
                T_tige = max(T_tige, T_side / nps)
                Nb = max(Nb, r["N"] / 2 + abs(r["M"]) / lev)
            else:
                T_tige = max(T_tige, max(0.0, -r["N"]) / n)
                Nb = max(Nb, r["N"])
        Ft = 0.9 * fub * As / 1.25 / 1000
        c_over = min((hp - pot.h) / 2, (bp - pot.b) / 2)

        def aire_eff(c, c_over=c_over):
            c = min(c, c_over)
            return (pot.b + 2 * c) * (pot.tf + 2 * c) + (0 if encastre else
                    (pot.b + 2 * c) * (pot.tf + 2 * c) + max(0.0, pot.h - 2 * pot.tf - 2 * c) * (pot.tw + 2 * c))
        lo, hi = 0.0, c_over
        for _ in range(50):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if aire_eff(mid) * fjd < Nb else (lo, mid)
        t_comp = hi * math.sqrt(3 * fjd / fy)
        m_bras = max(0.02, over - 0.05)
        t_trac = math.sqrt(4 * nps * T_tige * m_bras / (bp * fy)) if T_tige > 0 else 0.0
        t = max(0.012, math.ceil(max(t_comp, t_trac) * 1000 / 2) * 2 / 1000)
        ok = T_tige <= Ft and aire_eff(c_over) * fjd >= Nb and t <= 0.050
        cand = dict(classe=classe, n=n, d=d, hp=hp, t=t, T=T_tige, Ft=Ft, t_comp=t_comp, t_trac=t_trac, ok=ok, Nb=Nb)
        if ok:
            best = cand
            break
        if best is None or T_tige / Ft < best["T"] / best["Ft"]:
            best = cand
    frott = 0.2 * Nc
    beche = Hm > frott
    c = best
    return dict(type=h.pieds, platine=f"{bp * 1000:.0f} × {c['hp'] * 1000:.0f} × {c['t'] * 1000:.0f} mm",
                tiges=f"{c['n']} tiges M{c['d']} classe {c['classe']}, crosse ou plaque d'ancrage, scellement ≥ {20 * c['d']} mm",
                N_compression_kN=round(Nc, 2), N_soulevement_kN=round(Nt, 2), H_kN=round(Hm, 2), M_kNm=round(Mm, 2),
                T_tige_kN=round(c["T"], 2), Ft_Rd_kN=round(c["Ft"], 1), ratio=round(c["T"] / c["Ft"], 3),
                fjd_MPa=round(fjd / 1e3, 1), t_compression_mm=round(c["t_comp"] * 1000, 1),
                t_traction_mm=round(c["t_trac"] * 1000, 1),
                beche=("bêche (IPE 80 soudé sous platine) nécessaire" if beche else
                       "frottement suffisant (0,2·N), bêche non nécessaire"), ok=c["ok"],
                masse_platine_kg=round(bp * c["hp"] * c["t"] * 7850, 1))


# ------------------------------------------------------------------ métré
def metre(h: Hangar, pot: Profil, trav: Profil, pa: dict, cv: dict, pi: dict) -> dict:
    n = h.n_portiques
    m_pot = 2 * n * h.hauteur * pot.masse
    m_trav = 2 * n * (h.L_versant + h.debord / math.cos(h.alpha)) * trav.masse
    n_pannes = 2 * pa["nb_par_versant"]
    m_pan = n_pannes * h.longueur * pa["masse_kg_m"] * 1.05          # éclissage / recouvrement
    n_lier = (h.liernes * 2 * pa["nb_par_versant"] * (n - 1))
    m_lier = n_lier * pa["entraxe_m"] * 0.888                        # rond Ø12 : 0,888 kg/m
    m_cv = 0.0
    if cv.get("systeme") == "croix":
        d_t = int(cv["poutre_au_vent"]["rond"][1:])
        d_v = int(cv["palees"]["rond"][1:])
        lg_t = 2 * 2 * 2 * math.hypot(h.entraxe_reel, cv["poutre_au_vent"]["panneau_m"]) * math.ceil(h.L_versant / cv["poutre_au_vent"]["panneau_m"])
        lg_v = 2 * 2 * 2 * math.hypot(h.entraxe_reel, h.hauteur)
        m_cv = lg_t * math.pi * (d_t / 1000) ** 2 / 4 * 7850 + lg_v * math.pi * (d_v / 1000) ** 2 / 4 * 7850
    m_plat = 2 * n * pi["masse_platine_kg"]
    sous = m_pot + m_trav + m_pan + m_lier + m_cv + m_plat
    assemblage = 0.08 * (m_pot + m_trav) + 0.03 * sous              # platines d'about, goussets, raidisseurs, boulons
    total = sous + assemblage
    surf = h.longueur * (h.portee + 2 * h.debord)
    couv = 2 * h.longueur * (h.L_versant + h.debord / math.cos(h.alpha)) * 1.10   # recouvrements
    return dict(n_portiques=n, entraxe_m=round(h.entraxe_reel, 3),
                poteaux=dict(profil=pot.nom, nombre=2 * n, longueur_u_m=h.hauteur, kg=round(m_pot, 1)),
                traverses=dict(profil=trav.nom, nombre=2 * n, longueur_u_m=round(h.L_versant + h.debord / math.cos(h.alpha), 3), kg=round(m_trav, 1)),
                pannes=dict(profil=pa["profil"], nombre=n_pannes, longueur_m=h.longueur, kg=round(m_pan, 1)),
                liernes=dict(designation="rond Ø12 fileté", nombre=n_lier, kg=round(m_lier, 1)),
                contreventement_kg=round(m_cv, 1), platines_kg=round(m_plat, 1),
                assemblages_kg=round(assemblage, 1), total_kg=round(total, 0),
                surface_couverte_m2=round(surf, 2), ratio_kg_m2=round(total / surf, 1),
                couverture_bac_m2=round(couv, 1), peinture_m2=round(total / 1000 * 25, 1),
                tiges_ancrage_u=2 * n * int(pi["tiges"].split()[0]))


# ------------------------------------------------------------------ calcul complet
def calculer(h: Hangar) -> HangarResult:
    notes: list[str] = []
    ch = charges(h)
    pa = pannes(h, ch)
    # charge réelle des pannes rapportée au m² de versant
    ch["g_pannes_m2"] = round(pa["masse_kg_m"] * 9.81e-3 / pa["entraxe_m"] + 0.01, 3)
    ch["G_toit"] = (h.g_couverture + h.g_divers + ch["g_pannes_m2"]) / math.cos(h.alpha) * ch["e"]
    v, n2 = choisir_profils(h, ch)
    notes += n2
    pot, trav = profil(v["poteau"]["profil"]), profil(v["traverse"]["profil"])
    an = v.pop("_analyse")
    cv = contreventement(h, ch, pot, _n_poteau(an))
    pi = pieds(h, pot, an)
    reac = {name: c["reactions"] for name, c in an["combos"].items()}
    acr = v["alpha_cr"]
    if acr < 10:
        notes.append(f"αcr = {acr:.1f} < 10 : effets du second ordre pris en compte par amplification des moments ".replace(".", ",")
                     + f"(facteur 1/(1−1/αcr) = {1 / (1 - 1 / acr):.2f}) — EC3 5.2.2(5B).".replace(".", ",", 1))
    else:
        notes.append(f"αcr = {acr:.1f}".replace(".", ",") + " ≥ 10 : analyse au premier ordre suffisante (EC3 5.2.1).")
    if h.type == "preau":
        notes.append("Préau ouvert : coefficients nets de toiture isolée φ = 0 ; à revoir si des stockages "
                     "obstruent le dessous de la toiture.")
    notes.append(f"Bracons de traverse (maintien de la semelle inférieure) au droit des pannes, entraxe "
                 f"{v['bracons_m']:.2f}".replace(".", ",") + " m, au moins sur le quart de portée côté poteaux.")
    notes.append(f"Vitesse de référence du vent vb = {h.vb:g}".replace(".", ",") + f" m/s, terrain catégorie {h.terrain} : à confirmer "
                 f"(pas d'annexe nationale ivoirienne).")
    mt = metre(h, pot, trav, pa, cv, pi)
    ok = v["ok"] and pa["ok"] and cv["ok"] and pi["ok"]
    vt = dict(ch["vent"], **{k: v_ for k, v_ in ch["cp"].items()})
    char = dict(entraxe_portiques_m=round(ch["e"], 3), G_toit_kN_m=round(ch["G_toit"], 3), Q_toit_kN_m=round(ch["Q_toit"], 3),
                g_pannes_kN_m2=ch["g_pannes_m2"],
                cas_vent={k: {kk: tuple(round(x, 3) for x in vv) for kk, vv in c.items()} for k, c in ch["cas_vent"].items()})
    combos = {}
    for name, c in an["combos"].items():
        combos[name] = dict(alpha_cr=round(c["alpha_cr"], 2) if math.isfinite(c["alpha_cr"]) else None,
                            fleche_faitage_mm=round(c["fleche_faitage_mm"], 1),
                            deplacement_tete_mm=round(c["deplacement_tete_mm"], 1),
                            **{g: {k: round(x, 2) for k, x in b.items() if not k.startswith("M_sign")}
                               for g, b in c["barres"].items()})
    v["combinaisons"] = combos
    return _clean(HangarResult(hangar=asdict(h), vent=vt, charges=char, portique=v, pannes=pa, contreventement=cv,
                        pieds=pi, metre=mt, ok=ok, notes=notes,
                        reactions={k: {s: {kk: round(x, 2) for kk, x in r.items()} for s, r in rr.items()}
                                   for k, rr in reac.items()}))


def _clean(r: HangarResult) -> HangarResult:
    """Convertit les scalaires numpy en types Python (sortie JSON)."""
    def c(x):
        if isinstance(x, dict):
            return {k: c(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return type(x)(c(v) for v in x)
        if isinstance(x, np.bool_):
            return bool(x)
        if isinstance(x, np.floating):
            return float(x)
        if isinstance(x, np.integer):
            return int(x)
        return x
    for f in ("vent", "charges", "portique", "pannes", "contreventement", "pieds", "reactions", "metre"):
        setattr(r, f, c(getattr(r, f)))
    r.ok = bool(r.ok)
    return r
