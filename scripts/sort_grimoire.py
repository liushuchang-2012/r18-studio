# -*- coding: utf-8 -*-
"""把词库 grimoire.json 的每张表按语义分组重排（只调顺序，不增删条目）。"""
import argparse, functools, io, json, os, re, shutil, sys, time

# ---- 中文拼音序（Windows CompareStringW，zh-CN 排序规则按拼音；不可用时回退字符串比较）----
try:
    _CMP = __import__("ctypes").windll.kernel32.CompareStringW
except Exception:
    _CMP = None

def coll_cmp(a, b):
    a = a or ""
    b = b or ""
    if a == b:
        return 0
    if _CMP:
        r = _CMP(0x804, 0, a, -1, b, -1)  # 0x804 = zh-CN
        if r:
            return r - 2
    la, lb = a.lower(), b.lower()
    return (la > lb) - (la < lb)

def label(item):
    """界面显示的那个词：优先中文，没有中文就用英文 tag。"""
    return (item.get("zh") or item.get("tag") or "").strip()

def R(*pats):
    return [re.compile(p, re.I) for p in pats]

GROUPS = {
  "镜头": [
    ("景别·景深", R(r"panorama|wide_shot|full_shot|full_body|medium_shot|mid_shot|close[-_ ]?up|extreme_close|cowboy_shot|bust|upper_body|lower_body|half[-_ ]?body|headshot|portrait|profile|face_focus|hand_focus|foot_focus|feet")),
    ("视角·机位", R(r"from_(side|above|below|back|behind|outside|inside)|front_view|back_view|side_view|rear_view|looking_(at_viewer|away)|top[-_]down|dutch_angle|pov|three_quarter|fisheye|wide_angle|over_the_shoulder")),
    ("人数·焦点", R(r"^(solo|1girl|1boy|2girls|multiple|everyone|group_picture|female_focus|male_focus|pair|duo)")),
    ("构图·取景", R(r"column_lineup|composition|framing|cropped|out_of_frame|negative_space|symmetr|rule_of_thirds|border|wide_image|vertical|horizontal|letterbox")),
    ("画面形式", R(r"game_cg|screencap|comic|manga|artbook|official_art|reference_sheet|doujin|sketch|lineart|watercolou?r|ink|pixel|3d|render|photograph|photo|illustration|concept_art|poster|cover|wallpaper|chibi|monochrome|greyscale|spot_color")),
  ],
  "人物": [
    ("性别·人数", R(r"^(female|male|1girl|1boy|2girls|2boys|multiple_girls|multiple_boys|solo|everyone|genderswap|androgynous|futanari|futa)$")),
    ("身份·职业", R(r"princess|queen|king|knight|maid|nurse|teacher|student|idol|witch|soldier|ninja|pirate|thief|priest|nun|dancer|cheerleader|ballerina|waitress|police|doctor|scientist|officer|general|emperor|bride|mother|sister|gym_leader|magical_girl|vampire|angel|demon|elf|mermaid|office_lady|race_queen|valkyrie|commander")),
    ("头发", R(r"hair|bangs|braid|ponytail|ahoge|twintail|sidelock|bob|undercut|forehead|bald|sidelocks")),
    ("眼睛", R(r"eye|pupil|iris|eyelash|eyebrow")),
    ("皮肤", R(r"skin|freckle|mole|tan|tanned|tanlines|scar|baby fat|makeup|tattoo")),
    ("体型·身材", R(r"breast|chest|waist|hip|thigh|muscle|abs|belly|height|tall|petite|chubby|slim|body|leg|foot|hand|finger|navel|collarbone|neck|shoulder|arm")),
    ("非人·兽化", R(r"ears|tail|horn|wing|halo|fang|claw|scale|feather|tentacle|sclera|heterochromia|monster|kemonomimi")),
    ("属性·称谓", R(r"crossdressing|trap|otoko_no_ko|otokonoko|mesugaki|milf|onee|shota|loli|gyaru|tsundere|yandere")),
  ],
  "服饰": [
    ("连衣裙·连体", R(r"dress|gown|bodysuit|leotard|swimsuit|bikini|jumpsuit|overalls|apron|one[-_]piece|sarashi|yukata|kimono|hanfu|qipao|cheongsam")),
    ("上装", R(r"shirt|blouse|jacket|coat|sweater|hoodie|vest|tank_top|crop_top|suit|tuxedo|uniform|sleeve|collar|tie|scarf|shawl|cloak|cape|robe")),
    ("下装·袜子", R(r"skirt|pants|trousers|shorts|jeans|thighhigh|pantyhose|stocking|sock|tights|garter|legwear|leggings|kneehigh|leg_warmer")),
    ("内衣", R(r"bra|panties|underwear|lingerie|boxer|briefs|thong|camisole|slip|bandeau|strap")),
    ("鞋", R(r"shoe|boot|sneaker|sandal|heel|loafer|slipper|barefoot|footwear|geta|uwabaki")),
    ("头部·发饰", R(r"hat|cap|hairband|hair_ribbon|hair_tie|hairclip|hairpin|hair_ornament|hair_bobbles|hair_flower|headdress|headwear|headpiece|head_wreath|crown|tiara|hood|veil|halo|headphone|beret|bonnet|ribbon|bow|headband")),
    ("饰品·配件", R(r"necklace|earring|ear_ornament|piercing|ring|bracelet|anklet|choker|glasses|sunglasses|mask|watch|belt|sash|glove|mitten|bag|backpack|purse|umbrella|parasol|fan|brooch|jewelry|neckwear|wedding_band")),
    ("身体附着·妆造", R(r"wing|tail|horn|armor|tattoo|makeup|eyeshadow|lipstick|lipgloss|nail|lips|facepaint|bandage|marking|ears")),
    ("材质·质感", R(r"latex|leather|denim|fur|crystal|canvas|fluffy|see-through|lace|silk|velvet|mesh|transparent|glossy")),
  ],
  "表情": [
    ("眉毛", R(r"eyebrow|brow_|_brow")),
    ("眼睛·眼神", R(r"eye|pupil|iris|eyelash|squint|glow|sparkl|heterochromia|wink|tsurime|tareme|blindfold")),
    ("嘴·口型", R(r"mouth|lip|tongue|teeth|fang|gasp|gnaw")),
    ("笑", R(r"smile|grin|laugh|smirk|giggl|happy")),
    ("哭·悲", R(r"cry|tear|sob|sad|wail|lonely|gloom|depress")),
    ("怒·不悦", R(r"angry|rage|frown|annoyed|glare|pout|scowl|disgust|jealous|envy")),
    ("羞·羞怯", R(r"blush|embarrass|shy|fluster|nervous|tsundere")),
    ("惊·呆·困", R(r"surpris|shock|blank|bored|sleepy|expressionless|confus|think|dazed|stare|exhaust|hollow|empty_eyes")),
    ("特殊表情", R(r"ahegao|torogao|dark_persona|crazy|drunk|endured|restrained|smug|yandere|naughty|multiple_persona|spasm|twitch|trembl|orgasm|rape_face")),
  ],
  "动作": [
    ("基本姿态", R(r"standing|sitting|lying|on_back|on_stomach|on_side|kneeling|squat|crouch|seiza|leaning|walking|running|jumping|floating|fallen|pose|bent_over|reclining|straddl|stretch|curtsy|yokozuwari|wariza|prone|stance|afloat")),
    ("手·臂", R(r"arm|hand|finger|palm|wrist|elbow|shoulder|holding|hug|reaching")),
    ("腿·脚", R(r"leg|foot|feet|knee|thigh|toe|lap|crossed_legs")),
    ("视线·朝向", R(r"look|gaze|eye_contact|facing|turn|head|nod|tilt|towards|salute")),
    ("亲密·互动", R(r"kiss|embrace|carry|feed|dance|handshake|caress|poke|shared|mimikaki|bathing|lap_pillow|grop|grind|lick|slap|spank|pat")),
    ("脱衣·露出", R(r"undress|strip|pull|zipper|top_down|bottom_up|nude|open_legs|panty|bikini|presenting")),
    ("性行为", R(r"sex|cunnilingus|fellatio|paizuri|handjob|footjob|masturbat|spread|tied|bondage|ahegao|penetrat|insert|oral")),
  ],
  "场景道具": [
    ("室内场景", R(r"room|classroom|bedroom|kitchen|bathroom|office|hall|corridor|library|cafe|shop|store|church|temple|castle|indoors|interior|studio|stage|floor|tatami")),
    ("室外场景", R(r"outdoors|street|park|beach|sea|ocean|lake|river|forest|mountain|field|garden|sky|city|rooftop|desert|snow|ruins|alley|bridge|waterfall|amusement_park|disney|land")),
    ("家具·器物", R(r"chair|table|bed|desk|sofa|couch|shelf|window|door|mirror|curtain|lamp|carpet|pillow|blanket|bathtub|vase|book|notebook|pencil|paintbrush|watch|bag|umbrella|fan|cup|bottle|lantern|clock|box")),
    ("食物·饮品", R(r"food|apple|bread|cake|tea|coffee|dish|sushi|fruit|drink|wine|egg|burger|candy|cane|aubergine|bouquet|plum")),
    ("武器", R(r"weapon|sword|gun|knife|spear|bow|shield|rifle|pistol|blade|scythe|scabbard|dagger")),
    ("动植物", R(r"flower|plant|tree|leaf|leaves|bird|cat|dog|fish|insect|butterfly|petal|grass|reptile|crow|penguin|chick|dragonfly|wisteria|cherry_blossom|hibiscus|shell")),
    ("光影·天气·特效", R(r"light|glow|shadow|rain|snow|fog|mist|particle|sparkle|bokeh|sunset|sunrise|night|cloud|flare|reflection|smoke|dust|blurry|depth_of_field|ripple|wave|swirl|bubble|shredded_paper")),
    ("风格·题材", R(r"cyberpunk|steampunk|fantasy|sci[-_]?fi|vintage|retro|gothic|horror|romance|futuristic|traditional|mecha|magic")),
  ],
  "可以涩涩": [
    ("胸部", R(r"breast|chest|nipple|areola|cleavage|puffy|bust|underboob|sideboob")),
    ("性器·私处", R(r"pussy|vagina|penis|cock|clitoris|testicle|ass\b|anus|pubic|mons|crotch|cameltoe|balls")),
    ("性行为", R(r"sex\b|blowjob|fellatio|paizuri|handjob|footjob|cunnilingus|anal|penetrat|fuck|deepthroat|thigh_sex|gokkun|orgasm|creampie|irrumatio|titfuck|from_behind|on_top|imminent")),
    ("液体·体液", R(r"cum|semen|sweat|drool|saliva|pee|milk|precum|wet|dripping")),
    ("束缚·玩具", R(r"bondage|tied|bound|rope|shibari|leash|collar|blindfold|gag|cuff|vibrator|dildo|plug|beads|whip|harness|cage|clamp|hitachi|wooden_horse")),
    ("着装状态", R(r"bra|panties|nude|naked|topless|bottomless|underwear|lingerie|no_bra|no_panties|clothed|clothes|strap|bandeau|tubetop")),
    ("体位·姿势", R(r"spread|legs|m_legs|upside|missionary|doggystyle|cowgirl|stacked|all_fours|kneel|suspension|frogtie|straddle|girl_on_top|sitting_on")),
    ("伤痕·病态", R(r"blood|bleed|bruise|cut\b|cuts\b|scar|wound|bandage|stitch|scrape|sprain|stab|nosebleed|scarred")),
    ("情境·标签", R(r"nsfw|suggestive|hetero|public|underwater|incest|naughty")),
  ],
  "NSFW Tags": [
    ("性器·私处", R(r"pussy|vagina|penis|clitoris|testicle|ass\b|anus|pubic|mons|nipple|areola|cervix|cameltoe")),
    ("性行为", R(r"oral|fellatio|insertion|penetration|deep|fuck|anal|sex|footjob|thigh|hairjob|gokkun|smother|fisting|fruit_insertion|masturbation|fingering|cunnilingus|facesitting|grinding|handjob|spanking|spank|buttjob|breast_feeding|groping|pegging|facial|enema|gangbang|public|bestiality|vore|incest|spitroast|nyotaimori|wakamezake|femdom|clothed_sex|happy_sex|crotch_rub|breast sucking")),
    ("液体·体液", R(r"cum|ejaculat|pee|lactation|sweat|milk|drool")),
    ("束缚·玩具", R(r"bondage|tied|shibari|gag|vibrator|dildo|plug|beads|piercing|clamp|cage|harness|leash|bdsm|pillory|slave|wooden_horse|cock_ring")),
    ("露出·状态", R(r"uncensored|no_pussy|peeing|spread_ass|puffy|large_insertion|futanari|stomach_bulge|wide_hips|huge_ass|mound_of_venus|disembodied_limb")),
  ],
}

FALLBACK = {"镜头": "作品·画师", "人物": "角色·作品", "场景道具": "道具·其他"}

COLOR_HUE = [
  ("红", r"red|crimson|firebrick|maroon|tomato|salmon"),
  ("橙", r"orange|coral|peach|apricot|tangerine|pumpkin"),
  ("黄", r"yellow|gold|khaki|lemon|olive|mustard|wheat|beige|ivory|cream"),
  ("绿", r"green|lime|mint|emerald|jade|chartreuse"),
  ("青", r"cyan|aqua|turquoise|teal|aquamarine"),
  ("蓝", r"blue|navy|azure|steelblue|royal|indigo|cerulean|cobalt"),
  ("紫", r"purple|violet|magenta|fuchsia|lavender|lilac|plum|orchid|mauve"),
  ("粉", r"pink|rose|blush"),
  ("棕", r"brown|chocolate|sienna|tan|peru|coffee|caramel|rust|sepia|umber|bronze"),
  ("黑白灰", r"gray|grey|silver|white|black|slate|charcoal|ghost"),
]

def pick_group(table, tag):
    rules = GROUPS.get(table) or []
    low = (tag or "").lower()
    for i, (name, pats) in enumerate(rules):
        for p in pats:
            if p.search(low):
                return i, name
    return len(rules), FALLBACK.get(table, "其他")

def pick_color(tag):
    low = (tag or "").lower()
    for i, (name, pat) in enumerate(COLOR_HUE):
        if re.search(pat, low):
            return i, "色系·" + name
    return len(COLOR_HUE), "色系·其他"

def sort_table(table, items):
    if table == "色板":
        keyed = [(pick_color(it.get("tag"))[0], pick_color(it.get("tag"))[1], i, it) for i, it in enumerate(items)]
    else:
        keyed = [(pick_group(table, it.get("tag"))[0], pick_group(table, it.get("tag"))[1], i, it) for i, it in enumerate(items)]
    def _cmp(A, B):
        if A[0] != B[0]:
            return A[0] - B[0]
        c = coll_cmp(label(A[3]), label(B[3]))
        return c if c else A[2] - B[2]
    keyed.sort(key=functools.cmp_to_key(_cmp))
    return [k[3] for k in keyed], keyed

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "grimoire.json"))
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    path = os.path.abspath(args.path)
    data = json.load(io.open(path, encoding="utf-8"))
    out = {}
    for table, items in data.items():
        seq, keyed = sort_table(table, items)
        out[table] = seq
        groups = []
        for k in keyed:
            if not groups or groups[-1][0] != k[1]:
                groups.append([k[1], 0])
            groups[-1][1] += 1
        print("[%s] %d -> %s" % (table, len(items), "  ".join("%s %d" % (g, n) for g, n in groups)))
    if args.write:
        bak = path + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, bak)
        io.open(path, "w", encoding="utf-8", newline="").write(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
        print("written:", path)
        print("backup :", bak)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()