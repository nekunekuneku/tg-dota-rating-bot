"""Typical seconds of stuns per minute for each hero.

Median over OpenDota's parsed pro matches from the 60 days before 2026-12-02
(games over 15 minutes), via OpenDota's SQL explorer. Heroes with fewer than
10 games there are left out and use the general STUN_NORM instead.

Used so stuns are judged against what the hero can do: a Lion is expected to
stun a lot, and heroes that basically can't (Lycan, Slark, Anti-Mage...) skip
the stun part of the score instead of losing points for it.
"""

NO_STUN_BELOW = 0.25  # a hero this low doesn't really stun: skip stuns for them

STUNS_PER_MIN: dict[int, float] = {
    1: 0.2,  # Anti-Mage
    2: 1.21,  # Axe
    3: 1.93,  # Bane
    5: 1.62,  # Crystal Maiden
    6: 0,  # Drow Ranger
    7: 3.31,  # Earthshaker
    8: 0,  # Juggernaut
    9: 0.81,  # Mirana
    10: 0.29,  # Morphling
    11: 0.13,  # Shadow Fiend
    12: 0,  # Phantom Lancer
    13: 0.27,  # Puck
    14: 1.29,  # Pudge
    16: 1.02,  # Sand King
    17: 0.63,  # Storm Spirit
    18: 0.82,  # Sven
    19: 0.77,  # Tiny
    21: 0.88,  # Windranger
    22: 0.41,  # Zeus
    23: 1.03,  # Kunkka
    25: 0.93,  # Lina
    26: 2.4,  # Lion
    27: 2.17,  # Shadow Shaman
    28: 1.06,  # Slardar
    29: 0.99,  # Tidehunter
    30: 0.64,  # Witch Doctor
    31: 0.56,  # Lich
    32: 0,  # Riki
    33: 1.05,  # Enigma
    35: 0.23,  # Sniper
    36: 0.26,  # Necrophos
    37: 0.2,  # Warlock
    38: 1.24,  # Beastmaster
    39: 0,  # Queen of Pain
    40: 0,  # Venomancer
    41: 0.53,  # Faceless Void
    42: 1.03,  # Wraith King
    43: 0.11,  # Death Prophet
    44: 0,  # Phantom Assassin
    45: 0,  # Pugna
    46: 0,  # Templar Assassin
    47: 0,  # Viper
    48: 0.37,  # Luna
    49: 1.35,  # Dragon Knight
    50: 0.32,  # Dazzle
    51: 1.44,  # Clockwerk
    52: 0.53,  # Leshrac
    53: 0,  # Nature's Prophet
    54: 0,  # Lifestealer
    55: 0.42,  # Dark Seer
    56: 0,  # Clinkz
    57: 0,  # Omniknight
    58: 0.28,  # Enchantress
    59: 0,  # Huskar
    60: 0.08,  # Night Stalker
    61: 0,  # Broodmother
    62: 0.85,  # Bounty Hunter
    63: 0,  # Weaver
    64: 1.03,  # Jakiro
    65: 1.2,  # Batrider
    67: 0,  # Spectre
    68: 0.55,  # Ancient Apparition
    69: 0.46,  # Doom
    70: 0.32,  # Ursa
    71: 1.64,  # Spirit Breaker
    72: 0.9,  # Gyrocopter
    73: 0.93,  # Alchemist
    74: 1.66,  # Invoker
    75: 0,  # Silencer
    76: 2.19,  # Outworld Destroyer
    77: 0.06,  # Lycan
    78: 1.14,  # Brewmaster
    79: 0.77,  # Shadow Demon
    80: 1.3,  # Lone Druid
    81: 1.04,  # Chaos Knight
    84: 1.18,  # Ogre Magi
    85: 0,  # Undying
    86: 1.01,  # Rubick
    87: 0,  # Disruptor
    88: 2.14,  # Nyx Assassin
    89: 1.25,  # Naga Siren
    90: 0,  # Keeper of the Light
    91: 0.02,  # Io
    93: 0,  # Slark
    96: 1.07,  # Centaur Warrunner
    97: 1.1,  # Magnus
    98: 0,  # Timbersaw
    99: 0,  # Bristleback
    100: 1.0,  # Tusk
    101: 0,  # Skywrath Mage
    102: 0,  # Abaddon
    105: 0.39,  # Techies
    106: 1.75,  # Ember Spirit
    107: 0.43,  # Earth Spirit
    108: 3.0,  # Underlord
    109: 0,  # Terrorblade
    110: 0.15,  # Phoenix
    111: 1.29,  # Oracle
    112: 0.43,  # Winter Wyvern
    114: 0.8,  # Monkey King
    119: 3.29,  # Dark Willow
    120: 0.83,  # Pangolier
    121: 0.47,  # Grimstroke
    123: 1.18,  # Hoodwink
    126: 0,  # Void Spirit
    128: 0.64,  # Snapfire
    129: 1.72,  # Mars
    131: 0.82,  # Ringmaster
    135: 0.45,  # Dawnbreaker
    136: 1.3,  # Marci
    137: 1.7,  # Primal Beast
    138: 0.51,  # Muerta
    145: 0.22,  # Kez
    155: 0.26,  # Largo
}
