extends Node2D
func _ready():
	var f = FileAccess.open("user://a2i.txt", FileAccess.WRITE)
	f.store_string("A2I-DONE godot4 " + OS.get_name() + " tex=" + str(load("res://icon.png").get_width()))
	f.close()
func _draw():
	draw_rect(Rect2(0, 0, 4000, 4000), Color(0.1, 0.5, 0.3))
	draw_circle(Vector2(300, 400), 120, Color(1, 0.8, 0))
	draw_texture_rect(load("res://icon.png"), Rect2(100, 600, 200, 200), false)
