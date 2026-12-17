# DS Decomp Studio

Logiciel pour organiser la décompilation (matching decomp) de jeux Nintendo DS à plusieurs, humains et IA.

*English summary: a local web app + CLI on top of [ds-decomp (dsd)](https://github.com/AetiasHax/ds-decomp),
mwccarm, m2c, objdiff and decomp-permuter. It lists your DS projects, rates every unmatched function by
difficulty, cuts them into blocks of 50, and runs a shared work queue (claims live in each game repo under
`.studio/`, so people and AIs coordinate through GitHub). See [AGENTS.md](AGENTS.md) for AI agents.*

## Avancement des jeux

<!-- games:start -->
154 jeux, 138 publiés · 202306/1295762 fonctions matchées au total · mis à jour le 2026-12-17 par le bouton « Publier l'avancement sur GitHub » (onglet Jeux) ou `python studio.py progress`

| Jeu | Version | Studio | Code matché | Fonctions | Sous les règles | ROM | Dépôt |
|---|---|---|---|---|---|---|---|
| Tom and Jerry Tales | eu AJTP | Sensory Sweep | `██████████` 99.96% | 1929/1930 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/tom-and-jerry-tales) |
| Tom and Jerry Tales | usa AJTE |  | `██████████` 99.96% | 1929/1930 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/tom-and-jerry-tales-usa) |
| Heroes of Mana | eu AHEP | Brownie Brown | `█████████░` 93.05% | 8984/9251 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/heroes-of-mana) |
| LEGO Star Wars II | usa AL7E |  | `████████░░` 77.71% | 4481/4762 | — | ✅ | local (pas encore de match) |
| LEGO Star Wars II | usa AL7E |  | `████████░░` 76.97% | 4476/4762 | — | ✅ | local (pas encore de match) |
| LEGO Star Wars II | usa AL7E |  | `███████░░░` 74.33% | 4443/4762 | — | ✅ | local (pas encore de match) |
| LEGO Star Wars II | usa AL7E | Amaze Entertainment | `███████░░░` 73.47% | 4441/4762 | — | ✅ | local (pas encore de match) |
| LEGO Star Wars II | usa AL7E |  | `███████░░░` 73.47% | 4441/4762 | — | ✅ | local (pas encore de match) |
| LEGO Star Wars II | usa AL7E | Amaze Entertainment | `███████░░░` 67.82% | 4365/4763 | — | ✅ | [lego-star-wars-ii-the-original-trilogy-decomp](https://github.com/liolu/lego-star-wars-ii-the-original-trilogy-decomp) |
| The Sims 2 | eu ASJP |  | `██████░░░░` 64.07% | 4626/5060 | 1347/4973 | ✅ | local (pas encore de match) |
| Rayman Raving Rabbids | usa AR5E | Ubisoft Casablanca | `█████░░░░░` 53.26% | 2825/3607 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/R/rayman-rr) |
| Rr Native | usa  | Ubisoft Casablanca | `█████░░░░░` 52.99% | 2818/3607 | — | ✅ | local (pas encore de match) |
| Rr Native3 | usa  |  | `█████░░░░░` 52.99% | 2818/3607 | — | ✅ | local (pas encore de match) |
| Heroes of Mana | eu AHEP |  | `█████░░░░░` 52.47% | 7801/9264 | — | ✅ | local (pas encore de match) |
| Heroes of Mana | eu AHEP |  | `█████░░░░░` 52.47% | 7801/9264 | — | ✅ | local (pas encore de match) |
| The Sims 2 | eu ASJP | Amaze Entertainment | `█████░░░░░` 49.70% | 4369/5060 | 1192/5032 | ✅ | [sims-2-the-decomp](https://github.com/liolu/sims-2-the-decomp) |
| Heroesofmana | usa AHEE |  | `████░░░░░░` 43.92% | 7209/9264 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/heroes-of-mana-usa) |
| Pokemon_Dash | usa APDE | Ambrella | `████░░░░░░` 41.58% | 2481/3279 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-dash) |
| Heroesofmana | jp AHEJ |  | `████░░░░░░` 40.59% | 6304/9209 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/seiken-densetsu-heroes-of-mana) |
| Spider-Man 2 | usa AS2E | Vicarious Visions | `████░░░░░░` 38.70% | 1683/2837 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/spider-man-2-usa) |
| Ultimate Spider-Man | fra AUSF | Vicarious Visions | `███░░░░░░░` 33.68% | 2580/4592 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/U/ultimate-spider-man) |
| Cooking Mama | usa ACCE | Office Create | `███░░░░░░░` 33.42% | 1571/2551 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/cooking-mama) |
| The Sims 2 | eu ASJP |  | `███░░░░░░░` 31.94% | 3562/5060 | — | ✅ | local (pas encore de match) |
| Resident Evil: Deadly Silence | usa ABHE | Capcom | `███░░░░░░░` 31.40% | 3795/5824 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/R/resident-evil-deadly-silence) |
| Pokemon_Dash | usa APDE |  | `███░░░░░░░` 31.28% | 2334/3279 | — | ✅ | local (pas encore de match) |
| Diner Dash - Sizzle & Serve | usa A3EE |  | `███░░░░░░░` 29.74% | 1590/2718 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z149-diner-dash-sizzle-serve) |
| Aliceds | jp YALJ |  | `███░░░░░░░` 29.37% | 4309/7090 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/G/gakuen-alice-waku-waku-happy-friends) |
| City Life DS | eu CTLP |  | `███░░░░░░░` 27.23% | 1978/3355 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/city-life-ds) |
| Powerpuff Girls Z | jp YPPJ | Bandai Namco | `███░░░░░░░` 26.21% | 1497/2359 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/powerpuff-girls-z) |
| Farm Frenzy | usa BFZE | Alawar | `███░░░░░░░` 26.13% | 877/1208 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/F/farm-frenzy) |
| Sudokumaniac | eu AQMP | Frontline Studios | `███░░░░░░░` 25.92% | 417/704 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/sudokumaniacs) |
| Blue Dragon: Awakened Shadow | ger YBUD | Brownie Brown | `██░░░░░░░░` 24.39% | 5688/11800 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-awakened-shadow) |
| Gera | usa AGEE |  | `██░░░░░░░░` 24.04% | 1188/2540 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/G/goldeneye-rogue-agent) |
| SimCity Creator | eu YC2P | EA | `██░░░░░░░░` 23.01% | 3828/6580 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/simcity-creator) |
| Madagascar | eu AMGP | Vicarious Visions | `██░░░░░░░░` 22.12% | 1806/3444 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/M/madagascar) |
| Childrenmana | usa ASEE | Nex Entertainment | `██░░░░░░░░` 21.99% | 4696/9011 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/children-of-mana) |
| Dragon Ball Origins | eu CDZP | Game Republic | `██░░░░░░░░` 21.06% | 3062/5118 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/dragon-ball-origins) |
| Pokemon_Dash | usa APDE |  | `██░░░░░░░░` 19.57% | 1815/3279 | — | ✅ | local (pas encore de match) |
| Luminousarc2 | eu YL2P | Imageepoch | `██░░░░░░░░` 19.19% | 3063/7441 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/luminous-arc-2) |
| Zoo Keeper | eu AZKP | Success | `██░░░░░░░░` 18.56% | 822/2206 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/zoo-keeper) |
| Db Kai Rpg | eu BRPP | Monolith Soft | `██░░░░░░░░` 17.82% | 1126/2127 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/dragon-ball-z-attack-of-the-saiyans) |
| Zootycoonds | eu AZTP | Altron | `█░░░░░░░░░` 14.92% | 774/1353 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/zoo-tycoon-ds) |
| Spyro: Shadow Legacy | usa ASSE | Amaze Entertainment | `█░░░░░░░░░` 14.43% | 1770/3697 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/spyro-shadow-legacy) |
| Nfsu2 | usa AUGE | Pocketeers | `█░░░░░░░░░` 13.48% | 721/2147 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/N/need-for-speed-underground-2) |
| MySims | usa AQIE | EA | `█░░░░░░░░░` 12.92% | 2953/6820 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/M/mysims) |
| Thrillville | usa YTVE | Frontier Developments | `█░░░░░░░░░` 12.73% | 3691/9903 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/thrillville-off-the-rails) |
| Code Lyoko | usa AL5E | Game Machine Studios | `█░░░░░░░░░` 11.46% | 2403/7474 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/code-lyoko) |
| Spore Creatures | usa YSPE | Amaze Entertainment | `█░░░░░░░░░` 11.23% | 3723/12008 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/spore-creatures) |
| Harvest Moon DS | usa ABCE | Marvelous | `█░░░░░░░░░` 10.45% | 2736/5133 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/harvest-moon-ds) |
| Harvest Moon DS | usa ABCE |  | `█░░░░░░░░░` 10.38% | 2719/5133 | — | ✅ | local (pas encore de match) |
| Harvest Moon DS | usa ABCE |  | `█░░░░░░░░░` 10.38% | 2719/5133 | — | ✅ | local (pas encore de match) |
| The Simpsons Game | usa YSZE | Amaze Entertainment | `█░░░░░░░░░` 10.36% | 3686/8968 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/simpsons-game) |
| Pokemon Ss | fra IPGF | Game Freak | `█░░░░░░░░░` 9.75% | 3618/34145 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-version-argent-soulsilver) |
| Spider-Man: Web of Shadows | x CS5X | Amaze Entertainment | `█░░░░░░░░░` 9.72% | 2532/5846 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/spider-man-web-of-shadows) |
| Pct | jp TBWJ | Creatures | `█░░░░░░░░░` 9.58% | 1979/5324 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z085-pokemon-card-game-asobikata-ds) |
| SimAnimals | eu CM3P | EA | `█░░░░░░░░░` 9.13% | 815/2923 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/simanimals) |
| Disgaea Ds | usa CDGE |  | `█░░░░░░░░░` 7.79% | 587/3563 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/disgaea-ds) |
| Eyeshield 21 | jp AE4J | Eighting | `█░░░░░░░░░` 7.03% | 3239/21940 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/E/eyeshield-21) |
| Livly Garden | jp BLIJ | Brownie Brown | `█░░░░░░░░░` 6.29% | 1751/9012 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/livly-garden) |
| Dinosaurs | usa CD5E | Ubisoft Quebec | `█░░░░░░░░░` 5.53% | 1047/10536 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/battle-of-giants-dinosaurs) |
| Star Wars: Lethal Alliance | eu AWUP | Ubisoft | `░░░░░░░░░░` 4.94% | 1706/8569 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/star-wars-lethal-alliance) |
| Poke Ranger | usa ARGE | HAL Laboratory | `░░░░░░░░░░` 4.26% | 1142/7304 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-ranger) |
| Craftingmama | usa BQ8E | Office Create | `░░░░░░░░░░` 4.06% | 1608/6423 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/crafting-mama) |
| Fairy Tail: Madoushi | jp BH6J | Konami | `░░░░░░░░░░` 3.78% | 2285/11096 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/F/fairy-tail-madoushi) |
| Fairy Tail: Kardia | jp TFTJ | Konami | `░░░░░░░░░░` 3.46% | 2918/12899 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/F/fairy-tail-kardia) |
| Professor Layton and the Spectre's Call | eu BLFP | Level-5 | `░░░░░░░░░░` 2.88% | 1026/8430 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/professor-layton-and-the-spectre-s-call) |
| Star Wars Episode III | eu ASTP | Ubisoft | `░░░░░░░░░░` 2.62% | 1118/6518 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/star-wars-episode-iii-revenge-of-the-sit) |
| Ntr-P-Yybp | eu YYBP | Feelplus | `░░░░░░░░░░` 2.13% | 643/16145 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-plus) |
| Shrek Forever After | eu VSKV | Griptonite Games | `░░░░░░░░░░` 1.92% | 116/12253 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/shrek-forever-after) |
| Club House Games | usa ATDE | Agenda | `░░░░░░░░░░` 1.81% | 627/8314 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/club-house-games) |
| Vivapinatads | usa CP3E | Rare | `░░░░░░░░░░` 1.26% | 162/6802 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/V/viva-pinata-pocket-paradise) |
| Everything's Rosie | eu TERP |  | `░░░░░░░░░░` 1.00% | 251/2868 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z151-everything-s-rosie) |
| Raa Raa the Noisy Lion | eu TRAP |  | `░░░░░░░░░░` 0.96% | 248/2939 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z145-raa-raa-the-noisy-lion) |
| Saga3 | jp BZ3J | Square Enix | `░░░░░░░░░░` 0.91% | 168/10835 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/saga-3-jikuu-no-hasha-shadow-or-light) |
| Spider-Man 2 | eu AS2P | Vicarious Visions | `░░░░░░░░░░` 0.73% | 110/2847 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/spider-man-2-eu) |
| Sw:Cw-Rh | usa BW9E | Krome Studios | `░░░░░░░░░░` 0.66% | 86/6665 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/star-wars-the-clone-wars-republic-heroes) |
| The Penguins of Madagascar | eu VPEV | Griptonite Games | `░░░░░░░░░░` 0.62% | 316/8879 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/penguins-of-madagascar-the) |
| Doh | usa CIEE | Wicked Studios | `░░░░░░░░░░` 0.61% | 88/9688 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/dawn-of-heroes) |
| S.Mario64Ds | eu ASMP | Nintendo EAD | `░░░░░░░░░░` 0.56% | 712/11390 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/super-mario-64-ds) |
| The Settlers | usa AUZE | Blue Byte | `░░░░░░░░░░` 0.55% | 149/3931 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/the-settlers) |
| Rrr2 Ds | usa YRRE | Ubisoft Casablanca | `░░░░░░░░░░` 0.51% | 536/6201 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/R/rayman-raving-rabbids-2) |
| Valkyrie Profile - Covenant of the Plume | eu YVPP |  | `░░░░░░░░░░` 0.40% | 465/6431 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/V/valkyrie-profile-covenant-of-the-plume) |
| Wheelfortune | usa BW7E | Griptonite Games | `░░░░░░░░░░` 0.38% | 51/7389 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/W/wheel-of-fortune) |
| Vp Ds | jp YVPJ |  | `░░░░░░░░░░` 0.16% | 124/6431 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/V/valkyrie-profile-toga-o-seou-mono) |
| Sims 2 Pets | eu A4OP | Full Fat | `░░░░░░░░░░` 0.08% | 51/6258 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/sims-2-the-pets) |
| The Sims 2 | usa ASJE |  | `░░░░░░░░░░` 0.08% | 62/5059 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/sims-2-the-usa) |
| Super Peach | jp ASPJ | TOSE | `░░░░░░░░░░` 0.06% | 79/3928 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/super-princess-peach) |
| WarioWare - D.I.Y. | usa UORE |  | `░░░░░░░░░░` 0.05% | 66/10314 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/W/warioware-diy) |
| Advance Wars - Days of Ruin | usa YW2E |  | `░░░░░░░░░░` 0.04% | 44/10500 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/A/advance-wars-days-of-ruin) |
| Blue Dragon - Awakened Shadow | eu YBUP |  | `░░░░░░░░░░` 0.01% | 18/11800 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-awakened-shadow-europe) |
| Blue Dragon - Awakened Shadow | fra YBUF |  | `░░░░░░░░░░` 0.01% | 18/11800 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-awakened-shadow-france) |
| Blue Dragon - Awakened Shadow | ita YBUI |  | `░░░░░░░░░░` 0.01% | 18/11800 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-awakened-shadow-italy) |
| Legosw2 | jp AL7J |  | `░░░░░░░░░░` 0.01% | 4/4756 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/lego-star-wars-ii-the-original-trilo-jp) |
| Advancewarsp | eu AWRP |  | `░░░░░░░░░░` 0.00% | 0/7497 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/A/advance-wars-dual-strike) |
| Aoe_Myth | eu CEPP |  | `░░░░░░░░░░` 0.00% | 0/15730 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/A/age-of-empires-mythologies) |
| Beyblade - Metal Fusion | usa BBUE |  | `░░░░░░░░░░` 0.00% | 0/8827 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z171-beyblade-metal-fusion) |
| Blue Dragon - Awakened Shadow | usa YBUE |  | `░░░░░░░░░░` 0.00% | 0/11765 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-awakened-shadow-usa) |
| Blue Dragon Plus | jp YYBJ |  | `░░░░░░░░░░` 0.00% | 0/16115 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-plus-japan) |
| Blue Dragon Plus | usa YYBE |  | `░░░░░░░░░░` 0.00% | 0/16133 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/B/blue-dragon-plus-usa) |
| Castlevania1 | usa ACVE | Konami | `░░░░░░░░░░` 0.00% | 0/5759 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/castlevania-dawn-of-sorrow) |
| Castlevania2 | usa ACBE | Konami | `░░░░░░░░░░` 0.00% | 0/11883 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/castlevania-portrait-of-ruin) |
| Castlevania3 | usa YR9E |  | `░░░░░░░░░░` 0.00% | 0/10518 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/C/castlevania-order-of-ecclesia) |
| Crazy Machines | usa CRZE |  | `░░░░░░░░░░` 0.00% | 0/4834 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z148-crazy-machines) |
| D_Survivor2 | jp TDVJ |  | `░░░░░░░░░░` 0.00% | 0/8895 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/devil-survivor-2) |
| Dragon Quest Monsters - Joker 2 - Professional [b] | jp B2JJ |  | `░░░░░░░░░░` 0.00% | 0/13615 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/dragon-quest-monsters-joker-2-pro) |
| Dragonballz2 | usa A2SE |  | `░░░░░░░░░░` 0.00% | 0/3298 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/dragon-ball-z-supersonic-warriors-2) |
| Ds Training | eu ANDP | Nintendo SPD | `░░░░░░░░░░` 0.00% | 0/3002 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/D/dr-kawashima-s-brain-training-how-old-is) |
| Gera | fra AGEF |  | `░░░░░░░░░░` 0.00% | 0/2542 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/G/goldeneye-au-service-du-mal) |
| Giana Sisters DS | usa BZIE |  | `░░░░░░░░░░` 0.00% | 0/5756 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z150-giana-sisters-ds) |
| H Potter Gof | eu AHPP |  | `░░░░░░░░░░` 0.00% | 0/5489 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/harry-potter-and-the-goblet-of-fire) |
| Harrypottera | usa B7HE | EA Bright Light | `░░░░░░░░░░` 0.00% | 0/6418 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/harry-potter-and-the-deathly-hallows-par) |
| Higurasids03 | jp CHIJ |  | `░░░░░░░░░░` 0.00% | 0/1026 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/higurashi-no-naku-koro-ni-kizuna-iii-dai) |
| Howttydragon | eu BHDP | Griptonite Games | `░░░░░░░░░░` 0.00% | 0/9088 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/H/how-to-train-your-dragon) |
| Ironman2 | usa B2IE | Griptonite Games | `░░░░░░░░░░` 0.00% | 0/13596 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/I/iron-man-2) |
| Kuruma de DS | jp UZCJ |  | `░░░░░░░░░░` 0.00% | 0/18361 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z181-kuruma-de-ds) |
| Legosw2 | eu AL7P |  | `░░░░░░░░░░` 0.00% | 0/4777 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/lego-star-wars-ii-the-original-trilo-eu) |
| Luminous Arc | eu ANIP |  | `░░░░░░░░░░` 0.00% | 0/6545 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/luminous-arc) |
| Lunar - Genesis | eu ALUP |  | `░░░░░░░░░░` 0.00% | 0/2120 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/lunar-genesis) |
| Lunar Knights | eu ALKP |  | `░░░░░░░░░░` 0.00% | 0/1855 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/lunar-knights) |
| Mario&Luigi2 | eu ARMP |  | `░░░░░░░░░░` 0.00% | 0/4969 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/M/mario-luigi-partners-in-time) |
| Mariopartyds | eu A8TP |  | `░░░░░░░░░░` 0.00% | 0/16184 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/M/mario-party-ds) |
| Myst | usa YMYE | Hoplite Research | `░░░░░░░░░░` 0.00% | 0/2585 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/M/myst) |
| Nobunaga no Yabou DS | jp ANBJ |  | `░░░░░░░░░░` 0.00% | 0/10548 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/z177-nobunaga-no-yabou-ds) |
| Poke Dungeon | eu APHP | Chunsoft | `░░░░░░░░░░` 0.00% | 0/5645 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-mystery-dungeon-blue-rescue-team) |
| Pokedun Toki | eu YFTP |  | `░░░░░░░░░░` 0.00% | 0/10961 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-mystery-dungeon-explorers-of-tim) |
| Pokemon - Black Version [b] | int IRBO |  | `░░░░░░░░░░` 0.00% | 0/35943 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-black) |
| Pokemon - Diamond Version | usa ADAE |  | `░░░░░░░░░░` 0.00% | 0/26512 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-diamond-usa) |
| Pokemon - HeartGold Version | usa IPKE |  | `░░░░░░░░░░` 0.00% | 0/34148 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-heartgold-usa) |
| Pokemon B | o IRBO | Game Freak | `░░░░░░░░░░` 0.00% | 0/35943 | — | ✅ | local (pas encore de match) |
| Pokemon B2 | o IREO | Game Freak | `░░░░░░░░░░` 0.00% | 0/41423 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-black-version-2) |
| Pokemon Pl | fra CPUF | Game Freak | `░░░░░░░░░░` 0.00% | 0/34762 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-version-platine) |
| Pokemon_Dash | eu APDP |  | `░░░░░░░░░░` 0.00% | 0/3280 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-dash-eu) |
| Pokemon_Dash | jp APDJ |  | `░░░░░░░░░░` 0.00% | 0/3235 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-dash-jp) |
| Pokemon_Dash | kor APDK |  | `░░░░░░░░░░` 0.00% | 0/3319 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-dash-kor) |
| Psl | jp VPYJ | Koei Tecmo | `░░░░░░░░░░` 0.00% | 0/10184 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/pokemon-plus-nobunaga-no-yabou) |
| Pvz | usa BWBE | PopCap | `░░░░░░░░░░` 0.00% | 0/5608 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/plants-vs-zombies) |
| Pvz         | eu BWBY | PopCap | `░░░░░░░░░░` 0.00% | 0/5641 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/plants-vs-zombies-eu) |
| Pvz         | eu BWBX | PopCap | `░░░░░░░░░░` 0.00% | 0/5641 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/P/plants-vs-zombies-eu-2) |
| Radiant Historia | usa BRJE |  | `░░░░░░░░░░` 0.00% | 0/5104 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/R/radiant-historia) |
| Rayman Ds | eu ARYP | Ubisoft DC Studios | `░░░░░░░░░░` 0.00% | 0/3151 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/R/rayman-ds) |
| Ryuusei no Rockman - Leo | jp A6BJ |  | `░░░░░░░░░░` 0.00% | 0/12016 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/R/ryuusei-no-rockman-leo) |
| Sakura Note | jp BSAJ |  | `░░░░░░░░░░` 0.00% | 0/5008 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/sakura-note-ima-ni-tsunagaru-mirai) |
| Simscastaway | usa YS2E |  | `░░░░░░░░░░` 0.00% | 0/4552 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/sims-2-the-castaway) |
| Spider_Mansd | eu B3PP | Griptonite Games | `░░░░░░░░░░` 0.00% | 0/10144 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/S/spider-man-shattered-dimensions) |
| The Urbz Ds | usa ASIE | Griptonite Games | `░░░░░░░░░░` 0.00% | 0/3665 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/U/urbz-the-sims-in-the-city) |
| Toiinnocence | jp AYTJ |  | `░░░░░░░░░░` 0.00% | 0/14435 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/tales-of-innocence) |
| Toiinnocence | jp AYTJ |  | `░░░░░░░░░░` 0.00% | 0/14435 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/tales-of-innocence-jp) |
| Tomodachi Collection | jp CCUJ |  | `░░░░░░░░░░` 0.00% | 0/7355 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/tomodachi-collection) |
| Toy Shop | eu YYTP |  | `░░░░░░░░░░` 0.00% | 0/2626 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/toy-shop-tycoon) |
| Toy Story 3 | eu VT3V | n-Space | `░░░░░░░░░░` 0.00% | 0/5745 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/T/toy-story-3-eu) |
| Wariotouched | eu AZWP |  | `░░░░░░░░░░` 0.00% | 0/15528 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/W/warioware-touched) |
| Wizardry - Boukyaku no Isan | jp BWYJ |  | `░░░░░░░░░░` 0.00% | 0/4278 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/W/wizardry-boukyaku-no-isan) |
| Zelda_Ds:Ph | eu AZEP |  | `░░░░░░░░░░` 0.00% | 0/24616 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/L/legend-of-zelda-the-phantom-hourglass) |
| Zelda_Ds:Ph | jp AZEJ |  | `░░░░░░░░░░` 0.00% | 0/24581 | — | ✅ | [All-nds-decomp-games](https://github.com/liolu/All-nds-decomp-games/tree/main/games/Z/zelda-no-densetsu-mugen-no-sunadokei) |

*Code matché : part du code des fonctions (ARM9, ITCM, DTCM, overlays) qui recompile à l'octet près. Sous les règles : fonctions identiques à l'octet près ET dont la source passe toutes les règles [match] de [CODE-RULES.md](CODE-RULES.md) (les autres sont MATCH-PENDING ; — : jamais compté, `python studio.py rules <jeu>`). ROM ✅ : la ROM se reconstruit identique à l'originale.*
<!-- games:end -->

## Lancer

Double-clic sur `Studio.cmd` : le studio s'ouvre dans sa propre fenêtre (`desktop/`, petit programme Rust + WebView2
qui lance le serveur Python sans console ; sa sortie va dans `data/server.log`). Fermer la fenêtre arrête le serveur
et ses tâches (le programme demande confirmation si des tâches tournent). Compiler la fenêtre une fois :
`desktop\build.cmd` (toolchain Rust gnu + WinLibs). Sans elle, ou avec `Studio.cmd web`, l'app tourne comme avant
dans le navigateur sur http://127.0.0.1:8765.

## Ce que fait l'app

| Onglet | Rôle |
|---|---|
| **Jeux** | Tous les projets : % de code matché, état de la ROM, GitHub. **Ajouter** un jeu depuis une ROM de `roms/`, **retirer** un jeu (rangé dans `projets/_archive`, rien n'est supprimé), **cloner** un jeu publié par quelqu'un d'autre. |
| **Travailler** | Le jeu choisi : 6 niveaux de difficulté, les **blocs de 50 fonctions**, la liste des fonctions triées par difficulté, la **carte mémoire**, et les boutons des tâches machine (moulinette, auto-match, verify, ninja, permuter, publier). |
| **Queue** | Qui travaille sur quel bloc (tous les jeux), et la file des tâches machine avec leurs logs. |
| **Engine map** | Les jeux regroupés par studio, et le code moteur partagé entre deux jeux (base d'empreintes `fpdb.sqlite`). |
| **Progression** | XP, niveaux, butin, succès (repris de l'ancien dashboard). |
| **Réglages** | Ton nom, nombre de tâches en parallèle, modèle Qwen, publication des prises sur GitHub. |

### Difficulté

| Niveau | Règle |
|---|---|
| Portable | le même code machine est déjà matché dans un autre jeu : copier sa source |
| Facile → Légendaire | taille de la fonction (≤ 32, 96, 256, 640 octets, plus), un niveau plus facile si auto_match l'a trouvée *presque* bonne (near), un niveau plus dur si le brouillon m2c ne compile pas |

### Blocs et queue

- Les fonctions restantes sont découpées en blocs de 50 de même niveau, dans l'ordre des adresses (les fonctions
  voisines viennent souvent du même fichier source).
- Prendre un bloc écrit `.studio/claims/<bloc>.json` dans le repo du jeu, commit **seulement `.studio/`**, et
  pousse sur GitHub si le jeu a un remote. Deux personnes ne peuvent pas prendre le même bloc.
- Un bloc non touché depuis 48 h retourne dans la queue.
- "Recalculer les blocs" refait les blocs libres avec ce qui reste ; les blocs pris ne bougent pas.
- Bouton **Qwen** : Qwen (Ollama, sur ton PC) prend le bloc et essaie chaque fonction ; un match n'est gardé
  que si `match.py verify` passe.
- Bouton **Voir / brief** : fiche de travail du bloc, à copier-coller à Claude ou à une autre IA.

### Tâches machine

Une seule tâche à la fois par jeu, et au plus N en même temps (Réglages). Elles tournent dans Git Bash après
`env.sh`. Les logs complets sont dans `data/logs/`.

## En ligne de commande (pour les IA et les scripts)

```
python studio.py games
python studio.py blocks <jeu> --free
python studio.py claim <jeu> next --level 1 --who NOM --kind claude
python studio.py brief <jeu> <bloc>
python studio.py touch <jeu> <bloc> --note "func_x: manque le type de la structure"
python studio.py done <jeu> <bloc>
python studio.py release <jeu> <bloc>
python studio.py queue
python studio.py publish <jeu>
```

## Outils partagés (`gametools/`)

Les outils de matching (`auto_match.py`, `match.py`, `probe_compiler.py`, `draft.py`, `permute.py`,
`find_culprits.py`…) ont **une seule version**, dans `gametools/`. Ils lisent ce qui est propre au jeu (version
`usa`/`eu`/`jp`, nom de la ROM, zone `.text`) dans le projet via `tools/project.py` : les fichiers sont donc
identiques dans tous les jeux. Chaque jeu en garde une copie dans son repo (un clone d'un seul jeu fonctionne), et
le bouton « Mettre à jour les outils » (ou `python studio.py sync-tools`) recopie `gametools/` partout.
Pour améliorer un outil : modifier `gametools/`, puis synchroniser. `tools/configure.py` reste propre à chaque jeu.

### Quand la ROM ne se reconstruit plus (`find_culprits.py`)

Une fonction peut être à 100 % dans objdiff et casser quand même la ROM (literal pool dans un autre ordre, fonction
`static`, fichier qui décale tout). `python tools/find_culprits.py` compare chaque module reconstruit avec
l'original, octet par octet, et désigne le fichier fautif en **une seule compilation**. `--fix` retire les fichiers
fautifs non commités (rangés dans `build/culprits/`) et recommence jusqu'à ce que la ROM soit identique.
auto_match l'utilise tout seul : un lot dont le verify échoue n'est plus annulé en entier.

## Installation sur un autre PC

L'app attend ce dossier à côté de la boîte à outils DS :

```
decomp ds/
  studio/        ce repo
  projets/       un dossier par jeu (repos <jeu>-decomp)
  roms/          tes ROMs (jamais publiées)
  tools/         dsd, mwccarm, m2c, decomp-permuter, fingerprint.py, new_project.py
  env.sh         met les outils dans le PATH
  fpdb.sqlite    base d'empreintes (optionnelle)
```

Ou bien `DSSTUDIO_ROOT=<dossier>`. Python 3.10+ seulement (bibliothèque standard ; `psutil` conseillé pour
arrêter les tâches). Git Bash est nécessaire pour lancer les tâches sous Windows.

## Règles

- Jamais de ROM, d'assets ou de binaires du jeu sur GitHub : la publication refuse un repo qui suit des fichiers
  `.nds`, `.bin`, `extract/`, `build/`… ou des fichiers de plus de 20 Mo.
- Ne jamais utiliser de code source fuité. Salle blanche : le binaire et les projets publics seulement.
- Aucun commit sans `VERIFY PASSED`. Formater avec `pre-commit run clang-format` avant (le CI des jeux le vérifie, `.studio/` est exclu).
- Des octets identiques ne suffisent pas : une fonction ne compte comme matchée que si sa source passe aussi les
  règles [match] de [CODE-RULES.md](CODE-RULES.md) (pas d'accès par offset, pas de `extern` hors des headers, pas de
  faux code, pas de corps en `asm`). Sinon elle est `MATCH-PENDING` : gardée, signalée, pas comptée.
  `python studio.py rules <jeu> --pending` donne la liste ; le profil du projet est dans [AGENTS.md](AGENTS.md).

Licence : CC0-1.0.
