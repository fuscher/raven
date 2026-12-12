from dataclasses import dataclass


STILLWATER_WIKI = "https://huntshowdown.wiki.gg/wiki/Maps/Stillwater_Bayou"
STILLWATER_REVISION = 9797

# Local display translations. The source names stay in the map data for search and attribution.
COMPOUND_TRANSLATIONS = {
    "Godard Docks": "戈达德码头",
    "Blanc Brinery": "布兰克腌制厂",
    "Golden Acres": "金色田庄",
    "Salter's Pork": "索尔特养猪场",
    "Maw Battery": "莫尔炮台",
    "Sweetbell Flour": "甜铃面粉厂",
    "Arden Parish": "阿登教区",
    "Windy Run": "疾风溪",
    "Iron Works": "炼铁厂",
    "Wolfshead Arsenal": "狼首军械库",
    "Bradley and Craven Brickworks": "布拉德利与克雷文砖厂",
    "C&A Lumber": "C&A 木材厂",
    "Hemlock and Hide": "铁杉皮革厂",
    "Lawson Station": "劳森车站",
    "Fort Carmick": "卡米克堡",
    "Nicholls Prison": "尼科尔斯监狱",
    "Kingsnake Mine": "王蛇矿井",
    "Stanley Coal Company": "斯坦利煤炭公司",
    "Heritage Pork": "传家养猪场",
    "Pearl Plantation": "珍珠种植园",
    "Moses Poultry": "摩西养禽场",
    "Forked River Fishery": "岔河渔场",
    "Ash Creek Lumber": "灰溪木材厂",
    "Upper DeSalle": "上德萨勒",
    "Seven Sisters Estate": "七姐妹庄园",
    "Fort Bolden": "博尔登堡",
    "Darin Shipyard": "达林船厂",
    "Reeves Quarry": "里夫斯采石场",
    "Lower DeSalle": "下德萨勒",
    "Weeping Stone Mill": "泣石磨坊",
    "Pelican Island Prison": "鹈鹕岛监狱",
    "First Testimonial Church": "第一见证教堂",
    "Blackthorn Stockyard": "黑荆牲畜场",
    "Monteros Malt": "蒙特罗斯麦芽厂",
    "Terminus Railyard": "终点站铁路场",
    "Grizzly Lodge": "灰熊旅馆",
    "O'Donovan Stone": "奥多诺万石场",
    "Split River Mill": "分流河磨坊",
    "East Mountain Corn": "东山玉米地",
    "Deadfall Timber": "枯木伐木场",
    "La Plata Mine": "拉普拉塔矿井",
    "Oro Gordo Mine": "奥罗戈尔多矿井",
    "Machine Gorge": "机械峡谷",
    "Kingfisher Foundry": "翠鸟铸造厂",
    "Graystone Pit": "灰石采坑",
    "The Gasworks": "煤气厂",
    "Preston Oil": "普雷斯顿油田",
    "Miner's Folly": "矿工险地",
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
        ("alain", "阿兰父子渔场", "Alain & Son's Fish", "渔场据点。Wiki 记录的首领巢穴在主楼。"),
        ("alice", "爱丽丝农场", "Alice Farm", "农场据点，有两处可能的首领巢穴。"),
        ("blanchett", "布兰切特墓园", "Blanchett Graves", "墓园据点。教堂、地下墓室和陵墓都可能成为首领巢穴。"),
        ("catfish", "鲶鱼林", "Catfish Grove", "林地据点。Wiki 记录的首领巢穴在主楼。"),
        ("cyprus", "塞浦路斯棚屋", "Cyprus Huts", "棚屋据点。Wiki 记录的首领巢穴在主楼。"),
        ("darrow", "达罗牧场", "Darrow Livestock", "牧场据点，首领巢穴可能位于主楼的地上楼层或地下室。"),
        ("davant", "达万牧场", "Davant Ranch", "牧场据点，主楼内有两处可能的首领巢穴。"),
        ("healing-waters", "圣水教堂", "Healing-Waters Church", "教堂据点，教堂本体和下方墓室都可能成为首领巢穴。"),
        ("lockbay", "洛克湾码头", "Lockbay Docks", "码头据点，首领巢穴涉及主楼地面层和楼上。"),
        ("pitching", "皮钦火葬场", "Pitching Crematorium", "火葬场据点。Wiki 记录的首领巢穴在地下。"),
        ("port-reeker", "臭水港", "Port Reeker", "港口据点，Wiki 列有三处可能的首领巢穴。"),
        ("reynard", "雷纳德木材厂", "Reynard Mill & Lumber", "木材厂据点，两栋主建筑都可能成为首领巢穴。"),
        ("scupper", "斯卡珀湖", "Scupper Lake", "湖区据点。Wiki 记录的首领巢穴在主楼。"),
        ("stillwater-bend", "静水湾道", "Stillwater Bend", "河湾据点。Wiki 记录的首领巢穴在地下。"),
        ("madonna", "黑圣母礼拜堂", "The Chapel of Madonna Noire", "礼拜堂据点。Wiki 记录的首领巢穴在地下。"),
        ("slaughterhouse", "屠宰场", "The Slaughterhouse", "屠宰场据点。Wiki 记录的首领巢穴在主楼。"),
    ))
)
