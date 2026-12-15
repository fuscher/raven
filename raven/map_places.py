from dataclasses import dataclass


STILLWATER_WIKI = "https://huntshowdown.wiki.gg/wiki/Maps/Stillwater_Bayou"
STILLWATER_REVISION = 9797

# Local display translations. The source names stay in the map data for search and attribution.
COMPOUND_TRANSLATIONS = {
    "Godard Docks": "戈达德船厂",
    "Blanc Brinery": "布朗发酵食品厂",
    "Golden Acres": "金埃克斯农场",
    "Salter's Pork": "萨尔特养猪场",
    "Maw Battery": "巨口炮台",
    "Sweetbell Flour": "铃兰面粉厂",
    "Arden Parish": "阿登教区",
    "Windy Run": "风驰马场",
    "Iron Works": "钢铁厂",
    "Wolfshead Arsenal": "狼头军火库",
    "Bradley and Craven Brickworks": "布拉德利与克雷文砖厂",
    "C&A Lumber": "C&A 锯木厂",
    "Hemlock and Hide": "赫姆洛克皮革厂",
    "Lawson Station": "劳森火车站",
    "Fort Carmick": "卡密克要塞",
    "Nicholls Prison": "尼科尔斯监狱",
    "Kingsnake Mine": "王蛇矿井",
    "Stanley Coal Company": "斯坦利煤业公司",
    "Heritage Pork": "传承养猪场",
    "Pearl Plantation": "明珠种植园",
    "Moses Poultry": "摩西养鸡场",
    "Forked River Fishery": "叉河渔场",
    "Ash Creek Lumber": "灰溪锯木厂",
    "Upper DeSalle": "上德萨莱",
    "Seven Sisters Estate": "七姐妹庄园",
    "Fort Bolden": "博尔登要塞",
    "Darin Shipyard": "达林造船厂",
    "Reeves Quarry": "里夫斯采石场",
    "Lower DeSalle": "下德萨莱",
    "Weeping Stone Mill": "滴泪岩磨坊",
    "Pelican Island Prison": "佩利肯岛监狱",
    "First Testimonial Church": "最初证言教堂",
    "Blackthorn Stockyard": "黑刺围场",
    "Monteros Malt": "蒙特罗斯酒厂",
    "Terminus Railyard": "终点铁路站场",
    "Grizzly Lodge": "灰熊小屋",
    "O'Donovan Stone": "奥多诺万碎石场",
    "Split River Mill": "岔河磨坊",
    "East Mountain Corn": "东山玉米田",
    "Deadfall Timber": "枯树伐木场",
    "La Plata Mine": "拉普拉塔银矿场",
    "Oro Gordo Mine": "奥罗戈多金矿场",
    "Machine Gorge": "机械峡谷",
    "Kingfisher Foundry": "翠鸟铸造厂",
    "Graystone Pit": "灰岩采石场",
    "The Gasworks": "煤气厂",
    "Preston Oil": "普雷斯顿油田",
    "Miner's Folly": "荒唐矿工小镇",
}


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    x: float
    y: float
    english_name: str = ""
    summary: str = ""


# Alphabetical index positions intentionally do not use game coordinates.
STILLWATER = tuple(
    Place(place_id, name, 135 + index % 4 * 230, 110 + index // 4 * 125, english, summary)
    for index, (place_id, name, english, summary) in enumerate((
        ("alain", "阿兰家族渔场", "Alain & Son's Fish", "渔场据点。Wiki 记录的首领巢穴在主楼。"),
        ("alice", "爱丽丝农场", "Alice Farm", "农场据点，有两处可能的首领巢穴。"),
        ("blanchett", "布兰切特墓地", "Blanchett Graves", "墓地据点。教堂、地下墓室和陵墓都可能成为首领巢穴。"),
        ("catfish", "鲶鱼林地", "Catfish Grove", "林地据点。Wiki 记录的首领巢穴在主楼。"),
        ("cyprus", "赛普里斯木屋", "Cyprus Huts", "木屋据点。Wiki 记录的首领巢穴在主楼。"),
        ("darrow", "达罗畜牧场", "Darrow Livestock", "畜牧场据点，首领巢穴可能位于主楼的地上楼层或地下室。"),
        ("davant", "达文特牧场", "Davant Ranch", "牧场据点，主楼内有两处可能的首领巢穴。"),
        ("healing-waters", "治愈之水教堂", "Healing-Waters Church", "教堂据点，教堂本体和下方墓室都可能成为首领巢穴。"),
        ("lockbay", "洛克湾码头", "Lockbay Docks", "码头据点，首领巢穴涉及主楼地面层和楼上。"),
        ("pitching", "倾炬火葬场", "Pitching Crematorium", "火葬场据点。Wiki 记录的首领巢穴在地下。"),
        ("port-reeker", "雾人港口", "Port Reeker", "港口据点，Wiki 列有三处可能的首领巢穴。"),
        ("reynard", "雷纳德锯木厂", "Reynard Mill & Lumber", "锯木厂据点，两栋主建筑都可能成为首领巢穴。"),
        ("scupper", "泄水湖", "Scupper Lake", "湖区据点。Wiki 记录的首领巢穴在主楼。"),
        ("stillwater-bend", "静水营地", "Stillwater Bend", "营地据点。Wiki 记录的首领巢穴在地下。"),
        ("madonna", "黑夫人礼拜堂", "The Chapel of Madonna Noire", "礼拜堂据点。Wiki 记录的首领巢穴在地下。"),
        ("slaughterhouse", "屠宰场", "The Slaughterhouse", "屠宰场据点。Wiki 记录的首领巢穴在主楼。"),
    ))
)
