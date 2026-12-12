from dataclasses import dataclass


STILLWATER_WIKI = "https://huntshowdown.wiki.gg/wiki/Maps/Stillwater_Bayou"
STILLWATER_REVISION = 9797


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    x: float
    y: float
    english_name: str = ""
    summary: str = ""


ASHWATER = (
    Place("old-mill", "旧磨坊", 182, 112),
    Place("reed-crossing", "芦苇渡口", 297, 170),
    Place("low-bridge", "低水桥", 425, 288),
    Place("stone-yard", "灰石场", 687, 270),
    Place("lookout", "白桦瞭望台", 830, 162),
    Place("pump-house", "南岸泵房", 239, 448),
    Place("willow-bank", "柳湾码头", 762, 473),
)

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
