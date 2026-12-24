# 0039: Networks whose sites reach the map through other operators' feeds

Date: 2026-12-20. Status: accepted.

The feed health page (pipeline/status.py) lists every operator in the registry with a
coloured circle. Switched-off operators are grey. Some of them are not missing from the map at
all: their sites already come through a feed this project reads. A browser check on 20 December
2026 found that Moto's own open data answer for Moto CHARGE points to Monta, whose feed carries
Moto CHARGE sites under the codes GB MOT (6 on the map), and that Monta's feed also carries
EVCP Solutions' sites under its operator ID, GB CAG (2 on the map). Earlier records already
said EasyGo is now EZO (whose feed uses EasyGo's ID, GB EGO), that Drax Energy Solutions'
managed network is read as eight networks of its own (GB GFX), that Mer bought Elmtronics and
its Hubsta back office network, and that Blink bought Electric Blue Ltd (EB Charging).

On 20 December 2026 the repository owner asked for networks covered by other feeds to show
green on the feed health page, or to be removed from its list.

## Decisions

- **Shown, not removed.** Removing them would hide the record of what was checked and why, and
  would make the page's count of operators differ from the registry and the transparency page.
  Instead each is shown with the colour of the feeds that carry its sites, marked "through"
  those feeds, so it is green whenever they are.
- **Opt-in per operator, by the owner only.** `covered_by` in a switched-off operator's file
  records the date, the basis, the evidence and the switched-on operators whose feeds carry its
  sites. The registry checks that each named operator exists and is switched on; the model
  refuses it on a switched-on operator or naming the operator itself. Without it a switched-off
  operator stays grey, listed as switched off.
- **Counted where the codes are known.** Where the network's locations are sent under codes of
  their own (`country_code` and `party_id`), the page counts the map's locations those feeds
  send under them, and shows red, saying none of its locations are on the map, when there are
  none. Where they cannot be told apart (a network bought and folded into another), the page
  says they are not counted and shows the feeds' colour.
- **One colour from several feeds.** When the named feeds' colours agree, that colour is shown;
  when they differ, yellow (some problems).
- **Nothing is fetched or changed.** No request is made for a covered network, and no record
  in any feed is altered. status.json is unchanged: the colours are worked out when the page is
  built, from the named feeds' entries.
- **Visible.** The feed health page opens with each covered network's circle and "(through
  ...)", counts it under its colour, and lists all of them with their feeds, codes and counts
  under "Through other feeds". The transparency page says, in the network's row, which feeds
  carry its sites, with the basis and evidence.

## Consequences

- Seven networks (Moto Charge, EVCP Solutions, EasyGo, Drax Energy Solutions, Elmtronics,
  Hubsta and Electric Blue) move from grey to their feeds' colour. Trojan Energy is not
  included: the only sign that Connected Kerb bought it is press coverage, not confirmed by
  either company.
- An eighth joined them on 24 December 2026, by the owner's decision: ubitricity, which had
  been switched on. Its locations moved into Shell Recharge's feed on 23 December under Shell
  Recharge's codes, so they are not counted apart, and its own feed then refused its token.
- If a covered network moves to another platform, its count falls to zero and it shows red,
  which prompts a fresh check.
- Whether a feed carries all of a covered network's public sites is not always known (EVCP
  Solutions, Drax Energy Solutions); each file's basis says so.
