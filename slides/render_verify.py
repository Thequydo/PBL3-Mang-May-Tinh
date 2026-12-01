import fitz

doc = fitz.open(r"C:\DAIHOC\PBL3\slides\Slide_BaoCao_TienDo_PBL3_Nhom3.pdf")
print("Total pages:", len(doc))

for idx in [0, 1, 7, 17, 23, 24]:
    page = doc.load_page(idx)
    pix = page.get_pixmap(dpi=150)
    out_path = rf"C:\DAIHOC\PBL3\slides\verify_slide_{idx+1}.png"
    pix.save(out_path)
    print(f"Page {idx+1} saved to {out_path}")
