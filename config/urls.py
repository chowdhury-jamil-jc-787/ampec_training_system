from django.urls import path
from django.contrib.auth.views import LogoutView,PasswordResetCompleteView
from portal import chapter_views as ch, account_views as ac, deletion as delete
from portal import views as v,auth_views as auth
urlpatterns=[
    path('remove/<str:kind>/<int:pk>/',delete.delete_item,name='delete_item'),path('clear/<str:kind>/',delete.clear_data,name='clear_data'),
    path('account/profile/',ac.profile,name='profile'),path('account/avatar/',ac.avatar,name='avatar'),
    path('roles/',ac.roles,name='roles'),path('roles/new/',ac.role_edit,name='role_new'),path('roles/<int:pk>/',ac.role_edit,name='role_edit'),
    path('accounts/',ac.accounts,name='accounts'),path('accounts/<int:pk>/',ac.account_edit,name='account_edit'),
    path('revision/<int:pk>/publication/',ch.publication_files,name='publication_files'),
    path('revision/<int:pk>/publication/<str:kind>/',ch.publication_file,name='publication_file'),
    path('chapters/<int:pk>/',ch.chapter_admin,name='chapter_admin'),
    path('chapters/<int:pk>/edit/',ch.chapter_edit,name='chapter_edit'),
    path('chapters/<int:chapter_pk>/questions/new/',ch.question_edit,name='chapter_question_new'),
    path('chapters/<int:pk>/file/',ch.chapter_file,name='chapter_preview'),
    path('learn/<int:assignment_pk>/chapter/<int:pk>/file/',ch.chapter_file,name='chapter_file'),
    path('learn/<int:pk>/chapter/<int:cid>/<str:operation>/',ch.chapter_action,name='chapter_action'),
    path('assessments/',ch.assessment_queue,name='assessment_queue'),
    path('assessments/<int:pk>/',ch.chapter_review,name='chapter_review'),
    path('learn/<int:pk>/certificate/',ch.course_certificate,name='course_certificate'),
    path('learn/<int:pk>/certificate/issue/',ch.issue_certificate,name='issue_certificate'),
    path('',v.dashboard,name='dashboard'),path('login/',auth.sign_in,name='login'),path('logout/',LogoutView.as_view(),name='logout'),
    path('forgot/',auth.forgot,name='forgot'),path('reset/<uidb64>/<token>/',auth.ResetConfirm.as_view(),name='password_reset_confirm'),path('reset/done/',PasswordResetCompleteView.as_view(template_name='registration/reset_done.html'),name='password_reset_complete'),path('account/password/',auth.password_change,name='password_change'),
    path('employees/',v.employees,name='employees'),path('employees/new/',v.employee_edit,name='employee_new'),path('employees/<int:pk>/',v.employee_edit,name='employee_edit'),
    path('departments/',v.departments,name='departments'),path('departments/new/',v.department_edit,name='department_new'),path('departments/<int:pk>/',v.department_edit,name='department_edit'),
    path('library/',v.library,name='library'),path('library/new/',v.course_new,name='course_new'),path('library/<int:pk>/',v.course_detail,name='course_detail'),path('library/<int:pk>/archive/',v.course_archive,name='course_archive'),path('library/<int:course_pk>/revision/new/',v.revision_edit,name='revision_new'),
    path('revision/<int:pk>/',ch.revision_detail,name='revision_detail'),path('revision/<int:pk>/edit/',v.revision_edit,name='revision_edit'),path('revision/<int:pk>/publish/',ch.publish,name='publish'),path('revision/<int:pk>/retire/',v.retire,name='retire'),path('revision/<int:pk>/materials/new/',ch.material_add,name='material_add'),path('material/<int:pk>/remove/',v.material_remove,name='material_remove'),path('material/<int:pk>/file/',v.material_file,name='material_file'),
    path('revision/<int:revision_pk>/question/new/',ch.question_edit,name='question_new'),path('question/<int:pk>/edit/',ch.question_edit,name='question_edit'),path('question/<int:pk>/remove/',v.question_remove,name='question_remove'),
    path('assignments/',v.assignments,name='assignments'),path('assignments/new/',v.assign_new,name='assign_new'),path('assignments/<int:pk>/cancel/',v.assignment_cancel,name='assignment_cancel'),path('assignments/<int:pk>/invite/',v.assignment_invite,name='assignment_invite'),path('assignments/<int:pk>/verify/',v.verify_training,name='verify_training'),path('assessment/<int:pk>/review/',v.attempt_review,name='attempt_review'),
    path('my-training/',v.my_training,name='my_training'),path('learn/<int:pk>/',ch.learn,name='learn'),path('learn/<int:pk>/action/<str:operation>/',v.learning_action,name='learning_action'),path('evidence/<int:pk>/',v.evidence_file,name='evidence_file'),
    path('records/',v.records,name='records'),path('records/matrix/',v.training_matrix,name='training_matrix'),path('records/import/',v.legacy_import,name='legacy_import'),path('records/history/',v.legacy_records,name='legacy_records'),path('competencies/',v.competencies,name='competencies'),path('competencies/new/',v.competency_edit,name='competency_new'),path('competencies/<int:pk>/',v.competency_edit,name='competency_edit'),
    path('certificates/',v.certificates,name='certificates'),path('certificates/new/',v.certificate_new,name='certificate_new'),path('certificate/<int:pk>/file/',v.certificate_file,name='certificate_file'),path('audit/',v.audit_log,name='audit_log'),path('notifications/',v.notifications,name='notifications'),path('notifications/<int:pk>/',v.outbox_detail,name='outbox_detail'),path('reports/',v.exports,name='exports'),path('reports/<int:pk>/download/',v.export_file,name='export_file'),path('settings/',v.site_settings,name='site_settings'),
]
