fn main(){
 let v:Vec<i64>=std::env::args().skip(1).map(|x|x.parse().unwrap()).collect();
 println!("{}",(v[0]/10000).min(40)+(60-v[1]*5).clamp(0,60));
}
