# -*- coding: utf-8 -*-
tex_path = r'C:\DAIHOC\PBL3\slides\Slide_BaoCao_TienDo_PBL3_Nhom3.tex'

with open(tex_path, 'r', encoding='utf-8') as f:
    tex = f.read()

# Adjust height and vspace on slides 21, 22, 23, 24 for optimal breathing room
for img in [
    'live_dashboard_capture_zoom.png',
    'fig_demo_fifo_burst_zoom.png',
    'fig_demo_spq_starvation_zoom.png',
    'fig_demo_aapq_burst_stable_zoom.png'
]:
    old_str = f'\\includegraphics[width=15.0cm, height=5.90cm, keepaspectratio]{{figures/{img}}}'
    new_str = f'\\includegraphics[width=15.0cm, height=5.60cm, keepaspectratio]{{figures/{img}}}'
    tex = tex.replace(old_str, new_str)

# On breadboard and alarm photos (slides 19 and 20), set height=5.65cm
tex = tex.replace(
    r'\includegraphics[height=5.85cm, width=15.0cm, keepaspectratio]{figures/mach_breadboard_thuc_te_zoom.png}',
    r'\includegraphics[height=5.65cm, width=15.0cm, keepaspectratio]{figures/mach_breadboard_thuc_te_zoom.png}'
)
tex = tex.replace(
    r'\includegraphics[height=5.85cm, width=15.0cm, keepaspectratio]{figures/fig_hardware_boot_alarm_zoom.png}',
    r'\includegraphics[height=5.65cm, width=15.0cm, keepaspectratio]{figures/fig_hardware_boot_alarm_zoom.png}'
)
tex = tex.replace(
    r'\includegraphics[width=12.8cm, height=5.85cm, keepaspectratio]{figures/sodo_mo_phong_wokwi.png}',
    r'\includegraphics[width=12.5cm, height=5.65cm, keepaspectratio]{figures/sodo_mo_phong_wokwi.png}'
)
tex = tex.replace(
    r'\includegraphics[height=5.85cm, keepaspectratio]{figures/fig_exp2_high_burst_bar_zoom.png}',
    r'\includegraphics[height=5.65cm, keepaspectratio]{figures/fig_exp2_high_burst_bar_zoom.png}'
)

with open(tex_path, 'w', encoding='utf-8') as f:
    f.write(tex)

print("Slide heights and spacing tuned successfully!")
