import os
import time
import math
import hashlib
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from werkzeug.utils import secure_filename

load_dotenv()

app = Flask(__name__)

# Konfigurasi Wajib dari Environment Variable (Kubernetes ConfigMap)
app.secret_key = os.getenv("SECRET_KEY", "edusmart_default_secret_key_123")
APP_ENV = os.getenv("APP_ENV", "Local-Minikube-Production")
SCHOOL_NAME = os.getenv("SCHOOL_NAME", "EduSmart Academy")
SCHOOL_TAGLINE = os.getenv("SCHOOL_TAGLINE", "Pendidikan Berkualitas untuk Semua")

# Direktori data diikat ke Persistent Volume Claim Kubernetes
db_dir = '/app/data' 
os.makedirs(db_dir, exist_ok=True)

# Lokasi database dan folder unggahan file diarahkan ke dalam volume penampung
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{os.path.join(db_dir, "database.db")}'
app.config['UPLOAD_FOLDER'] = os.path.join(db_dir, 'uploads')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# ========================================================
# MODEL DATABASE (PENGGANTI LIST DI RAM)
# ========================================================
class Material(db.Model):
    __tablename__ = 'materials'
    id = db.Column(db.Integer, primary_key=True)
    judul = db.Column(db.String(200), nullable=False)
    kategori = db.Column(db.String(100), nullable=False)
    oleh = db.Column(db.String(100), nullable=False)
    file_pdf = db.Column(db.String(200), nullable=True)
    kuis = db.relationship('Quiz', backref='material', cascade="all, delete-orphan", lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "judul": self.judul,
            "kategori": self.kategori,
            "oleh": self.oleh,
            "file_pdf": self.file_pdf,
            "kuis": [{
                "id_soal": q.id_soal,
                "pertanyaan": q.pertanyaan,
                "opsi": [q.opsi_a, q.opsi_b, q.opsi_c],
                "jawaban": q.jawaban
            } for q in self.kuis]
        }

class Quiz(db.Model):
    __tablename__ = 'quizzes'
    id = db.Column(db.Integer, primary_key=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=False)
    id_soal = db.Column(db.Integer, nullable=False)
    pertanyaan = db.Column(db.Text, nullable=False)
    opsi_a = db.Column(db.String(200), nullable=False)
    opsi_b = db.Column(db.String(200), nullable=False)
    opsi_c = db.Column(db.String(200), nullable=False)
    jawaban = db.Column(db.String(5), nullable=False)

class StudentScore(db.Model):
    __tablename__ = 'student_scores'
    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    materi = db.Column(db.String(200), nullable=False)
    nilai = db.Column(db.Integer, nullable=False)

with app.app_context():
    db.create_all()

# --- ENDPOINT TAMBAHAN UNTUK KUBERNETES PROBE ---
@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "healthy", "timestamp": time.time()}), 200

# --- ENDPOINT TAMBAHAN UNTUK STRESS TEST HPA ---
def _cpu_burn(duration_seconds=5.0):
    deadline = time.time() + duration_seconds
    result = 0
    while time.time() < deadline:
        for i in range(5000):
            result += math.sqrt(i) * math.log(i + 1)
        hashlib.sha256(str(result).encode()).hexdigest()
    return result

@app.route('/stress')
def stress():
    start = time.time()
    _cpu_burn(duration_seconds=5.0)
    elapsed = round(time.time() - start, 2)
    pod_name = os.getenv('HOSTNAME', 'Local-Machine')
    return f"Aplikasi stres sukses dipicu pada Pod: {pod_name} dalam {elapsed} detik!"

# --- PROSES RUTE UTAMA APLIKASI ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        if username == 'guru' and password == 'guru123':
            session['user'] = 'Indah'
            session['role'] = 'guru'
            return redirect(url_for('index'))
        elif username == 'siswa' and password == 'siswa123':
            session['user'] = 'Delisya'
            session['role'] = 'siswa'
            return redirect(url_for('index'))
        else:
            return render_template('login.html', error="Username atau Password Salah!")
    return render_template('login.html', school_name=SCHOOL_NAME, tagline=SCHOOL_TAGLINE)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
def index():
    if 'user' not in session:
        return redirect(url_for('login'))
        
    selected_material_id = request.args.get('materi_id', type=int)
    selected_material = None
    
    all_materials_raw = Material.query.all()
    materials_list = [m.to_dict() for m in all_materials_raw]
    scores_list = StudentScore.query.all()
    
    if selected_material_id and all_materials_raw:
        mat_obj = Material.query.get(selected_material_id)
        if mat_obj:
            selected_material = mat_obj.to_dict()

    return render_template(
        'index.html', 
        env=APP_ENV, 
        school_name=SCHOOL_NAME,
        tagline=SCHOOL_TAGLINE,
        materials=materials_list, 
        selected_material=selected_material,
        scores=scores_list,
        role=session['role'], 
        username=session['user']
    )

@app.route('/add-material', methods=['POST'])
def add_material():
    if session.get('role') != 'guru':
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    judul = request.form.get('judul')
    kategori = request.form.get('kategori')
    file = request.files.get('file_pdf')
    
    total_materi = Material.query.count()
    
    filename_saved = None
    if file and file.filename != '':
        filename_saved = secure_filename(file.filename)
        filename_saved = f"materi_{total_materi + 1}_{filename_saved}"
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename_saved))
    
    if judul and kategori:
        new_mat = Material(judul=judul, kategori=kategori, oleh=session['user'], file_pdf=filename_saved)
        db.session.add(new_mat)
        db.session.flush()
        
        pertanyaans = request.form.getlist('pertanyaan[]')
        opsis_a = request.form.getlist('opsi_a[]')
        opsis_b = request.form.getlist('opsi_b[]')
        opsis_c = request.form.getlist('opsi_c[]')
        jawabans = request.form.getlist('jawaban[]')
        
        for i in range(len(pertanyaans)):
            if pertanyaans[i].strip() != "":
                new_quiz = Quiz(
                    material_id=new_mat.id,
                    id_soal=i + 1,
                    pertanyaan=pertanyaans[i],
                    opsi_a=opsis_a[i],
                    opsi_b=opsis_b[i],
                    opsi_c=opsis_c[i],
                    jawaban=jawabans[i]
                )
                db.session.add(new_quiz)
                
        db.session.commit()
        
    return redirect(url_for('index'))

# PERBAIKAN PADA RUTE UNDUHAN: Menyesuaikan pemanggilan statis ke folder PV eksternal
@app.route('/static/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/submit-bulk-quiz', methods=['POST'])
def submit_bulk_quiz():
    if session.get('role') != 'siswa':
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    materi_id = int(request.form.get('materi_id'))
    mat = Material.query.get(materi_id)
    
    if mat:
        total_soal = len(mat.kuis)
        if total_soal == 0:
            return jsonify({"status": "error", "message": "Tidak ada kuis."})
            
        benar = 0
        for k in mat.kuis:
            field_name = f"jawaban_{k.id_soal}"
            jawaban_siswa = request.form.get(field_name)
            if jawaban_siswa == k.jawaban:
                benar += 1
        
        nilai_akhir = int((benar / total_soal) * 100)
        
        score_record = StudentScore(nama=session['user'], materi=mat.judul, nilai=nilai_akhir)
        db.session.add(score_record)
        db.session.commit()
        
        return jsonify({
            "status": "success", 
            "message": f"Selesai! Kamu menjawab benar {benar} dari {total_soal} soal. Nilai Akhir: {nilai_akhir} 🎉"
        })
            
    return jsonify({"status": "error", "message": "Materi tidak ditemukan"})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)