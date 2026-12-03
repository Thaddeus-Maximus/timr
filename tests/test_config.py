from timr import config


def test_color_rules():
    c = config.from_dict({"colors": [
        {"match": "^THF", "color": "blue"},
        {"match": "^SC$", "color": "#123456"},
        {"match": "[", "color": "red"},        # invalid regex
        {"match": "x", "color": "nonsense"},   # invalid colour
    ]})
    assert len(c.colors) == 2
    assert c.job_color("THF/SSACT") == "#1f64c8"
    assert c.job_color("SC") == "#123456"
    assert c.job_color("HE") == ""
    assert config.from_dict({}).job_color("THF") == ""
