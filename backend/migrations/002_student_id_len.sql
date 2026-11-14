-- BioPresensi — lebarkan ID subjek agar dapat memakai kode kelas `ID-59`.
-- Foreign key harus dilepas sementara sebelum tipe kolom diubah.

ALTER TABLE photos DROP FOREIGN KEY fk_photos_student;
ALTER TABLE attendance DROP FOREIGN KEY fk_attendance_student;

ALTER TABLE students MODIFY id VARCHAR(16) NOT NULL;
ALTER TABLE photos MODIFY student_id VARCHAR(16) NOT NULL;
ALTER TABLE attendance MODIFY student_id VARCHAR(16) NOT NULL;

ALTER TABLE photos
    ADD CONSTRAINT fk_photos_student
    FOREIGN KEY (student_id) REFERENCES students (id)
    ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE attendance
    ADD CONSTRAINT fk_attendance_student
    FOREIGN KEY (student_id) REFERENCES students (id)
    ON DELETE CASCADE ON UPDATE CASCADE;
